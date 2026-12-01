from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .forms import SupportReplyForm, SupportRequestForm
from .models import SupportMessage, SupportRequest
from .views import admin_login_required, organizations


def member_company(request):
    if not request.membership or request.membership.portal_only:
        raise PermissionDenied
    return request.organization


@login_required
@require_http_methods(["GET", "POST"])
def inbox(request):
    org = member_company(request)
    form = SupportRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            ticket = SupportRequest.objects.create(organization=org, subject=form.cleaned_data["subject"])
            SupportMessage.objects.create(
                ticket=ticket,
                author=request.user.username,
                administrative=False,
                body=form.cleaned_data["message"],
            )
        return redirect("member-support-ticket", ticket_id=ticket.pk)
    tickets = Paginator(org.support_requests.all(), 20).get_page(request.GET.get("requests"))
    return render(request, "platform_support.html", {"organization": org, "form": form, "tickets": tickets})


@login_required
@require_http_methods(["GET", "POST"])
def member_ticket(request, ticket_id):
    return conversation(request, member_company(request), ticket_id)


@admin_login_required
@require_http_methods(["GET", "POST"])
def admin_ticket(request, pk, ticket_id):
    org = get_object_or_404(organizations(request), pk=pk)
    return conversation(request, org, ticket_id)


def conversation(request, org, ticket_id):
    form = SupportReplyForm()
    if request.method == "POST":
        with transaction.atomic():
            ticket = get_object_or_404(org.support_requests.select_for_update(), pk=ticket_id)
            action = request.POST.get("action", "reply")
            if action in ("resolve", "reopen") and request.is_platform_admin:
                resolved = action == "resolve"
                if ticket.resolved == resolved:
                    return redirect(request.path)
                ticket.resolved = resolved
                body = "Marked this request as resolved." if resolved else "Reopened this request."
            elif action == "reply":
                form = SupportReplyForm(request.POST)
                if form.is_valid():
                    body = form.cleaned_data["message"]
                    ticket.resolved = False
                else:
                    body = None
            else:
                raise PermissionDenied
            if body:
                SupportMessage.objects.create(
                    ticket=ticket,
                    author=request.user.username,
                    administrative=request.is_platform_admin,
                    body=body,
                )
                ticket.save(update_fields=["resolved", "updated"])
                return redirect(request.path)
    else:
        ticket = get_object_or_404(org.support_requests, pk=ticket_id)
    return render(request, "platform_ticket.html", {"organization": org, "ticket": ticket, "form": form})
