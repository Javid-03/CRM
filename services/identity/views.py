from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from suite.tenancy import current
from suite.transport import InternalAccess

from .forms import MODULES, CompanyPolicyForm, DelegationForm, LoginForm, RegistrationForm, SeatForm
from .models import AccessEntry, Delegation, Membership, Organization

admin_login_required = login_required(login_url="admin-login")


def log_access(org, actor, change):
    AccessEntry.objects.create(organization=org, actor=actor.get_username(), change=change)


@require_GET
@InternalAccess
def campaign_policy(request):
    org = Organization.objects.filter(pk=current.get().company_id, status="Active").first()
    return JsonResponse({"enabled": bool(org and org.grants.get("crm")), "name": org.name if org else ""})


@never_cache
@require_http_methods(["GET", "POST"])
def register(request):
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                org = Organization.objects.create(name=form.cleaned_data["company_name"])
                Membership.objects.create(user=user, organization=org)
                log_access(org, user, "Registered company. Status is Pending.")
        except IntegrityError:
            form.add_error("username", "That username has just been taken.")
        else:
            login(request, user)
            return redirect("/")
    return render(request, "registration.html", {"form": form})


def organizations(request):
    if request.is_owner:
        return Organization.objects.all()
    if request.delegate:
        return request.delegate.organizations.all()
    raise PermissionDenied


@admin_login_required
def console(request):
    companies = (
        organizations(request)
        .annotate(open_requests=Count("support_requests", filter=Q(support_requests__resolved=False)))
        .order_by("-created")
    )
    return render(
        request,
        "control.html",
        {
            "organizations": companies,
            "delegates": Delegation.objects.select_related("user").order_by("user__username")
            if request.is_owner
            else [],
        },
    )


@admin_login_required
@require_http_methods(["GET", "POST"])
def company_settings(request, pk):
    allowed = organizations(request)
    modules = settings.DOMAINS if request.is_owner else request.delegate.modules
    with transaction.atomic():
        org = get_object_or_404(allowed.select_for_update(), pk=pk)
        policy = CompanyPolicyForm(
            request.POST if request.method == "POST" else None, org=org, modules=modules
        )
        if not request.is_owner:
            # Approval and suspension affect all modules and are reserved for the owner.
            policy.fields.pop("status")
            for key in modules:
                if not org.ceiling.get(key):
                    policy.fields[key].choices = [("", "Do not use")]
        if request.method == "POST" and policy.is_valid():
            changes = []
            previous = org.grants.copy()
            for key in modules:
                if policy.cleaned_data.get(key):
                    org.grants[key] = True
                else:
                    org.grants.pop(key, None)
            if request.is_owner:
                if org.status != policy.cleaned_data["status"]:
                    changes.append(f"Status: {org.status} → {policy.cleaned_data['status']}")
                org.status = policy.cleaned_data["status"]
            for key, label in MODULES:
                old = "enabled" if previous.get(key) else "disabled"
                new = "enabled" if org.grants.get(key) else "disabled"
                if old != new:
                    changes.append(f"{label}: {old} → {new}")
                if request.is_owner and bool(org.ceiling.get(key)) != bool(org.grants.get(key)):
                    changes.append(
                        f"Subadmins {'may enable' if org.grants.get(key) else 'cannot enable'} {label}."
                    )
            if changes:
                if request.is_owner:
                    org.ceiling = org.grants.copy()
                org.save()
                log_access(org, request.user, ". ".join(changes))
            return redirect("company-policy", pk=pk)
    ledger = Paginator(org.access_entries.all(), 25).get_page(request.GET.get("ledger"))
    tickets = Paginator(org.support_requests.all(), 20).get_page(request.GET.get("requests"))
    return render(
        request,
        "company_policy.html",
        {"organization": org, "form": policy, "ledger": ledger, "tickets": tickets},
    )


@admin_login_required
@require_http_methods(["GET", "POST"])
def seat(request, pk):
    if not request.is_owner:
        raise PermissionDenied
    org = get_object_or_404(Organization, pk=pk)
    form = SeatForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                portal = form.cleaned_data["portal_only"]
                Membership.objects.create(user=user, organization=org, portal_only=portal)
                log_access(
                    org,
                    request.user,
                    f"Added {'customer portal' if portal else 'company'} login {user.username}.",
                )
        except IntegrityError:
            form.add_error("username", "That username is already in use.")
        else:
            return redirect("company-policy", pk=pk)
    return render(request, "control_form.html", {"title": "Add login for " + org.name, "form": form})


@admin_login_required
@require_http_methods(["GET", "POST"])
def delegate(request, pk=None):
    if not request.is_owner:
        raise PermissionDenied
    record = get_object_or_404(Delegation, pk=pk) if pk else None
    post = request.POST if request.method == "POST" else None
    account = None if record else LoginForm(post)
    rights = DelegationForm(
        post,
        initial={
            "modules": record.modules,
            "organizations": record.organizations.all(),
            "enabled": record.user.is_active,
        }
        if record
        else {},
    )
    if request.method == "POST" and rights.is_valid() and (account is None or account.is_valid()):
        try:
            with transaction.atomic():
                if record:
                    record = Delegation.objects.select_for_update().get(pk=record.pk)
                else:
                    record = Delegation(user=account.save())
                old_companies = set(record.organizations.values_list("pk", flat=True)) if record.pk else set()
                old_modules = set(record.modules)
                old_enabled = record.user.is_active
                record.user.is_active = rights.cleaned_data["enabled"]
                record.user.save(update_fields=["is_active"])
                record.modules = rights.cleaned_data["modules"]
                record.save()
                record.organizations.set(rights.cleaned_data["organizations"])
                new_companies = {org.pk for org in rights.cleaned_data["organizations"]}
                changed = old_companies ^ new_companies
                if old_modules != set(record.modules) or old_enabled != record.user.is_active:
                    changed |= new_companies
                for org_id in changed:
                    result = "assignment removed"
                    if org_id in new_companies:
                        state = "enabled" if record.user.is_active else "disabled"
                        result = f"{state}, delegated modules: {', '.join(record.modules) or 'none'}"
                    AccessEntry.objects.create(
                        organization_id=org_id,
                        actor=request.user.username,
                        change=f"Subadmin {record.user.username}: {result}.",
                    )
        except IntegrityError:
            if account is None:
                raise
            account.add_error("username", "That username is already in use.")
        else:
            return redirect("control")
    title = f"Manage {record.user.username}" if record else "Create subadmin"
    return render(request, "control_form.html", {"title": title, "form": rights, "account_form": account})


@admin_login_required
@require_http_methods(["GET", "POST"])
def reset_delegate(request, pk):
    if not request.is_owner:
        raise PermissionDenied
    record = get_object_or_404(Delegation, pk=pk)
    form = SetPasswordForm(record.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("control")
    return render(
        request, "control_form.html", {"title": "Reset password for " + record.user.username, "form": form}
    )
