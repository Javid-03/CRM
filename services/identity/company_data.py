import hashlib
import json
from http.client import HTTPException
from tempfile import TemporaryFile
from urllib.error import HTTPError
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from suite.transport import DependencyError, client, service_request

REPORTS = {
    "crm": "Confirmed sales",
    "inventory": "Stock on hand",
    "mes": "Production orders and yield",
    "billing": "Invoice register and balances",
}


def available(request):
    if not request.membership or request.membership.portal_only or request.organization.status != "Active":
        raise PermissionDenied
    return {key: label for key, label in REPORTS.items() if key in request.grants}


def copy_export(service, operation, actor, output):
    req = service_request(service, "/internal/company-" + operation, actor=actor)
    digest = hashlib.sha256()
    size = 0
    try:
        with client.open(req, timeout=120) as response:
            expected = int(response.headers["Content-Length"])
            while chunk := response.read(128 * 1024):
                output.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            if size != expected:
                raise ValueError("Incomplete response")
    except (OSError, HTTPException, ValueError, TypeError) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise DependencyError(
            f"The {service.upper()} export could not be completed. Retry when the service is available."
        ) from exc
    return {"bytes": size, "sha256": digest.hexdigest()}


@never_cache
@login_required
@require_GET
def data_page(request):
    return render(request, "company_data.html", {"reports": available(request)})


@never_cache
@login_required
@require_GET
def report(request, service):
    reports = available(request)
    if service not in reports:
        raise PermissionDenied
    output = TemporaryFile()
    try:
        copy_export(service, "report", request.user.username, output)
        output.seek(0)
        return FileResponse(
            output,
            as_attachment=True,
            filename=f"{service}-{timezone.localdate()}.csv",
            content_type="text/csv; charset=utf-8",
        )
    except DependencyError as exc:
        output.close()
        return render(request, "company_data.html", {"reports": reports, "error": str(exc)}, status=503)
    except BaseException:
        output.close()
        raise


@never_cache
@login_required
@require_POST
def backup(request):
    reports = available(request)
    if not reports:
        raise PermissionDenied
    org = request.organization
    output = TemporaryFile()
    try:
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            files = {}
            for service in reports:
                with archive.open(service + ".jsonl", "w", force_zip64=True) as member:
                    files[service] = copy_export(service, "backup", request.user.username, member)
            manifest = {
                "format": 1,
                "company_id": str(org.pk),
                "company_name": org.name,
                "services": files,
                "completed_at": timezone.now().isoformat(),
            }
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        output.seek(0)
        return FileResponse(
            output,
            as_attachment=True,
            filename=f"{org.pk}-{timezone.now():%Y%m%d-%H%M%S}.zip",
            content_type="application/zip",
        )
    except DependencyError as exc:
        output.close()
        return render(request, "company_data.html", {"reports": reports, "error": str(exc)}, status=503)
    except BaseException:
        output.close()
        raise
