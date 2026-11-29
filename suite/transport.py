import hmac
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import ProxyHandler, Request, build_opener

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse

from .links import LINKS

client = build_opener(ProxyHandler({}))


class DependencyError(Exception):
    pass


class InternalAccess:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/healthz":
            return self.get_response(request)
        pair = (request.headers.get("X-Service"), settings.SERVICE)
        credential = settings.SERVICE_KEYS.get(pair)
        operation = "v1" if request.path.startswith("/v1/") else request.path.removeprefix("/internal/")
        if (
            not credential
            or operation not in LINKS[pair]
            or not hmac.compare_digest(
                request.headers.get("Authorization", "").encode(), f"Bearer {credential}".encode()
            )
        ):
            return JsonResponse({"error": "Service authentication required"}, status=403)
        return self.get_response(request)


def call(service, path, data=None, method="GET", query=None, actor="system"):
    url = settings.SERVICE_URLS[service] + path
    if query:
        url += "?" + urlencode(query)
    req = Request(
        url,
        method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "Authorization": "Bearer " + settings.SERVICE_KEYS[settings.SERVICE, service],
            "X-Service": settings.SERVICE,
            "Content-Type": "application/json",
            "X-Actor": quote(actor, safe=""),
        },
    )
    try:
        with client.open(req, timeout=8) as response:
            return json.load(response), response.status
    except HTTPError as exc:
        try:
            return json.load(exc), exc.code
        except (ValueError, UnicodeError):
            raise DependencyError(f"{service.upper()} returned an unavailable response") from exc
    except (URLError, OSError, ValueError) as exc:
        raise DependencyError(f"{service.upper()} is unavailable. Retry the operation.") from exc


def peer(service, path, data=None):
    result, status = call(service, "/internal/" + path, data, "POST" if data is not None else "GET")
    if status >= 500:
        raise DependencyError(result.get("error", "Dependency unavailable"))
    if status >= 400:
        raise ValidationError(result.get("error", "Referenced record is unavailable"))
    return result
