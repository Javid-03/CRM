import json
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import path, re_path
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from .bootstrap import first_owner
from .customer_portal import optout, tickets
from .transport import DependencyError, call

admin.site.site_header = "Foundry · Access management"


def access(user):
    groups = set(user.groups.values_list("name", flat=True))
    return {
        s: ("write" if user.is_superuser or s + ".write" in groups else "read")
        for s in settings.DOMAINS
        if user.is_superuser or groups.intersection({s + ".write", s + ".read"})
    }


@login_required
@ensure_csrf_cookie
def home(request):
    roles = access(request.user)
    return render(request, "workspace.html", {"access": roles}) if roles else redirect("/portal/")


@login_required
def overview(request):
    allowed = access(request.user)

    def fetch(service):
        try:
            data, status = call(service, "/v1/summary")
            if status == 200:
                return service, data
        except DependencyError:
            pass
        return service, {"unavailable": True}

    with ThreadPoolExecutor(max_workers=4) as pool:
        return JsonResponse(dict(pool.map(fetch, allowed)))


@require_http_methods(["GET", "POST"])
def proxy(request, service, route):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to continue."}, status=401)
    mode = access(request.user).get(service)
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

    if "billing" not in access(request.user):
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
    path("portal/", tickets),
    path("portal/<uuid:pk>/", tickets, name="customer-ticket"),
    path("unsubscribe/<str:token>/", optout),
    path("", home),
    path("setup/", first_owner),
    path("overview", overview),
    path("invoice-qr/<uuid:pk>", invoice_qr),
    path("login/", LoginView.as_view(template_name="login.html")),
    path("logout/", LogoutView.as_view()),
    path("access/", admin.site.urls),
    re_path(
        r"^api/(?P<service>crm|inventory|mes|billing)/(?P<route>[a-z]+(?:/[0-9a-f-]{36}(?:/[a-z]+)?)?)$",
        proxy,
    ),
]
