from importlib import import_module

from django.conf import settings
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.http import require_GET, require_POST

from .company_export import export_file
from .models import Event
from .resources import api, describe, payload, resources

domain = import_module(f"services.{settings.SERVICE}.domain")


@require_GET
def schema(request):
    result = {}
    for key, spec in domain.resources.items():
        result[key] = describe(spec)
        result[key]["actions"] = {
            k: {"label": action[0], "fields": getattr(domain, "action_fields", {}).get(k, [])}
            for k, action in spec.actions.items()
        }
    return JsonResponse(result)


@require_GET
def summary(request):
    return JsonResponse(
        {
            **domain.summary(),
            "events": list(
                Event.objects.values("description", "created", "actor", "resource", "record_id")[:8]
            ),
        }
    )


@api
@require_POST
def internal(request, name):
    if not hasattr(domain, "internal"):
        return JsonResponse({"error": "Unknown operation"}, status=404)
    return JsonResponse(domain.internal(name, payload(request)))


@api
def records(request, key, pk=None, command=None):
    return resources(request, domain.resources, key, pk, command)


routes = [
    path("internal/company-backup", export_file),
    path("internal/company-report", export_file, {"report": True}),
    path("v1/schema", schema),
    path("v1/summary", summary),
    path("internal/<slug:name>", internal),
    path("v1/<slug:key>", records),
    path("v1/<slug:key>/<uuid:pk>", records),
    path("v1/<slug:key>/<uuid:pk>/<slug:command>", records),
]
if settings.SERVICE == "crm":
    from services.crm.views import routes as crm_routes

    routes = crm_routes + routes
