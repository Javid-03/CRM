from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.urls import path


def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"service": settings.SERVICE, "ready": True})


urlpatterns = [path("healthz", health)]
if settings.SERVICE == "gateway":
    from .gateway import routes
else:
    from .domain_api import routes
urlpatterns += routes
