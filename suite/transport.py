import hmac
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse

from .links import LINKS
from .tenancy import LEGACY_ID, Scope, current, in_company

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
        try:
            tenant = UUID(request.headers["X-Workspace"])
            grants = json.loads(request.headers["X-Workspace-Grants"])
            if not isinstance(grants, dict) or any(
                k not in settings.DOMAINS or v not in ("read", "write") for k, v in grants.items()
            ):
                raise ValueError
            scope = Scope(tenant, unquote(request.headers.get("X-Workspace-Name", "")), grants)
        except (KeyError, ValueError, TypeError):
            return JsonResponse({"error": "Invalid workspace context."}, status=403)
        with in_company(scope):
            return self.get_response(request)


def service_request(service, path, data=None, method="GET", query=None, actor="system"):
    url = settings.SERVICE_URLS[service] + path
    if query:
        url += "?" + urlencode(query)
    return Request(
        url,
        method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "X-Workspace": str(current.get().company_id),
            "X-Workspace-Name": quote(current.get().name, safe=""),
            "X-Workspace-Grants": json.dumps(current.get().grants),
            "Authorization": "Bearer " + settings.SERVICE_KEYS[settings.SERVICE, service],
            "X-Service": settings.SERVICE,
            "Content-Type": "application/json",
            "X-Actor": quote(actor, safe=""),
        },
    )


def call(service, path, data=None, method="GET", query=None, actor="system"):
    req = service_request(service, path, data, method, query, actor)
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
    scope = current.get()
    if scope.company_id != LEGACY_ID:
        mode = scope.grants.get(service)
        writes = path in {"production", "shipment"}
        if not mode or (writes and mode != "write"):
            raise ValidationError(
                f"This operation requires {'write' if writes else 'read'} access to {service}."
            )
    result, status = call(service, "/internal/" + path, data, "POST" if data is not None else "GET")
    if status >= 500:
        raise DependencyError(result.get("error", "Dependency unavailable"))
    if status >= 400:
        raise ValidationError(result.get("error", "Referenced record is unavailable"))
    return result
