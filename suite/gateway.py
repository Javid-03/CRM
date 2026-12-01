import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.parse import urlsplit

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import Resolver404, path, re_path, resolve
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from django.views.generic import RedirectView

from services.identity import company_data, support
from services.identity import views as identity
from services.identity.forms import AdminAuthenticationForm, CompanyAuthenticationForm

from .bootstrap import first_owner
from .customer_portal import optout, tickets
from .transport import DependencyError, call


class CompanyLogin(LoginView):
    template_name = "login.html"
    authentication_form = CompanyAuthenticationForm

    def get_success_url(self):
        target = self.get_redirect_url()
        if target:
            try:
                destination = resolve(urlsplit(target).path).url_name
            except Resolver404:
                destination = None
            if destination in {
                "home",
                "overview",
                "invoice-qr",
                "customer-portal",
                "customer-ticket",
                "platform-support",
                "member-support-ticket",
                "register",
                "company-data",
                "company-report",
            }:
                return target
        return self.get_default_redirect_url()


class AdminLogin(LoginView):
    template_name = "login.html"
    authentication_form = AdminAuthenticationForm
    extra_context = {"admin_login": True}

    def get_success_url(self):
        target = self.get_redirect_url()
        return target if target.startswith("/control/") else "/control/"


@login_required
@ensure_csrf_cookie
def home(request):
    roles = request.grants
    if (
        request.organization
        and not roles
        and not (
            request.membership
            and request.membership.portal_only
            and request.organization.status == "Active"
            and request.organization.grants.get("crm")
        )
    ):
        return render(request, "company_status.html", {"organization": request.organization})
    return render(request, "workspace.html", {"access": roles}) if roles else redirect("/portal/")


@login_required
def overview(request):
    if request.is_platform_admin:
        return JsonResponse({"error": "A company login is required."}, status=403)
    allowed = request.grants

    def fetch(service):
        try:
            data, status = call(service, "/v1/summary")
            if status == 200:
                return service, data
        except DependencyError:
            pass
        return service, {"unavailable": True}

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(copy_context().run, fetch, service) for service in allowed]
        return JsonResponse(dict(f.result() for f in futures))


@require_http_methods(["GET", "POST"])
def proxy(request, service, route):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to continue."}, status=401)
    mode = request.grants.get(service)
    if not mode or request.method == "POST" and mode != "write":
        return JsonResponse({"error": "Your role does not grant this access."}, status=403)
    try:
        data = json.loads(request.body) if request.method == "POST" else None
        result, status = call(
            service, "/v1/" + route, data, request.method, request.GET.dict(), request.user.get_username()
        )
        return JsonResponse(result, status=status)
    except (ValueError, UnicodeError):
        return JsonResponse({"error": "Enter valid JSON."}, status=400)
    except DependencyError as exc:
        return JsonResponse({"error": str(exc)}, status=503)


@login_required
def invoice_qr(request, pk):
    import qrcode
    from qrcode.image.svg import SvgPathImage

    if "billing" not in request.grants:
        return HttpResponse(status=403)
    try:
        record, status = call("billing", f"/v1/invoice/{pk}")
    except DependencyError:
        return HttpResponse(status=503)
    if status != 200 or not record.get("signed_qr"):
        return HttpResponse(status=404)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(record["signed_qr"])
    return HttpResponse(qr.make_image(image_factory=SvgPathImage).to_string(), content_type="image/svg+xml")


routes = [
    path("company-data/", company_data.data_page, name="company-data"),
    path("company-data/reports/<slug:service>/", company_data.report, name="company-report"),
    path("company-data/backup/", company_data.backup, name="company-backup"),
    path("internal/campaign-policy", identity.campaign_policy),
    path("register/", identity.register, name="register"),
    path("control/", identity.console, name="control"),
    path("control/login/", AdminLogin.as_view(), name="admin-login"),
    path("control/logout/", LogoutView.as_view(next_page="admin-login"), name="admin-logout"),
    path("control/company/<uuid:pk>/", identity.company_settings, name="company-policy"),
    path("control/company/<uuid:pk>/login/", identity.seat, name="company-seat"),
    path(
        "control/company/<uuid:pk>/support/<int:ticket_id>/",
        support.admin_ticket,
        name="admin-support-ticket",
    ),
    path("support/", support.inbox, name="platform-support"),
    path("support/<int:ticket_id>/", support.member_ticket, name="member-support-ticket"),
    path("control/subadmin/new/", identity.delegate, name="delegate-new"),
    path("control/subadmin/<int:pk>/", identity.delegate, name="delegate-edit"),
    path("control/subadmin/<int:pk>/password/", identity.reset_delegate, name="delegate-password"),
    path("portal/", tickets, name="customer-portal"),
    path("portal/<uuid:pk>/", tickets, name="customer-ticket"),
    path("unsubscribe/<str:token>/", optout),
    path("", home, name="home"),
    path("setup/", first_owner),
    path("overview", overview, name="overview"),
    path("invoice-qr/<uuid:pk>", invoice_qr, name="invoice-qr"),
    path("login/", CompanyLogin.as_view(), name="company-login"),
    path("logout/", LogoutView.as_view(next_page="company-login")),
    path("access/", RedirectView.as_view(pattern_name="control")),
    re_path(
        r"^api/(?P<service>crm|inventory|mes|billing)/(?P<route>[a-z]+(?:/[0-9a-f-]{36}(?:/[a-z]+)?)?)$",
        proxy,
    ),
]
