from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .transport import DependencyError, call


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def tickets(request, pk=None):
    org = request.organization
    if request.is_platform_admin or (org and (org.status != "Active" or not org.grants.get("crm"))):
        raise PermissionDenied
    data = {"user_id": request.user.pk, "case": str(pk) if pk else None, "action": "detail" if pk else "list"}
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in ({"message", "feedback"} if pk else {"create"}):
            return render(request, "portal.html", {"error": "Unknown ticket action."}, status=400)
        data.update(
            {k: request.POST.get(k, "") for k in ("subject", "description", "rating", "feedback", "body")},
            action=action,
        )
    try:
        result, status = call("crm", "/internal/customer-portal", data, "POST")
    except DependencyError as exc:
        result, status = {"error": str(exc)}, 503
    if status >= 400:
        message = result.get("error", "Unable to open this ticket.")
        if status == 404:
            message = "No customer profile or ticket is available for this login."
        return render(request, "portal.html", {"error": message}, status=status)
    if request.method == "POST":
        return redirect("customer-ticket", pk=result["id"])
    return render(request, "portal.html", {"ticket": result} if pk else {"portal": result})


@never_cache
@require_http_methods(["GET", "POST"])
def optout(request, token):
    if request.method == "GET":
        return render(request, "unsubscribe.html")
    try:
        result, status = call("crm", "/internal/unsubscribe", {"token": token}, "POST")
    except DependencyError as exc:
        result, status = {"error": str(exc)}, 503
    return render(
        request, "unsubscribe.html", {"submitted": True, "error": result.get("error")}, status=status
    )
