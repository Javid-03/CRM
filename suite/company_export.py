"""Snapshot and report generation in the database owned by the current domain."""

import csv
import json
from datetime import datetime
from io import TextIOWrapper
from tempfile import TemporaryFile

from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import Event, Record
from .tenancy import LEGACY_ID, current


class SnapshotEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            return value.isoformat()
        return super().default(value)


def domain_models():
    return [*apps.get_app_config(settings.SERVICE).get_models(), Event]


def company_rows(model):
    if issubclass(model, Record):
        return model.objects.all()
    if model._meta.label_lower == "billing.series":
        return model.objects.filter(seller__company_id=current.get().company_id)
    raise ValueError(f"No backup ownership rule for {model._meta.label}.")


def schema_version():
    return sorted(
        [app, name]
        for app, name in MigrationRecorder(connection).applied_migrations()
        if app in ("suite", settings.SERVICE)
    )


def write_snapshot(stream):
    header = {
        "format": 1,
        "service": settings.SERVICE,
        "company_id": str(current.get().company_id),
        "captured_at": timezone.now().isoformat(),
        "migrations": schema_version(),
    }
    stream.write(json.dumps(header) + "\n")
    for model in domain_models():
        rows = company_rows(model).order_by("pk").iterator(chunk_size=500)
        serializers.serialize("jsonl", rows, stream=stream, cls=SnapshotEncoder)


def spreadsheet_value(value):
    # A company-controlled SKU or name is text even when opened in a spreadsheet.
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value
    return value


def write_report(stream):
    from importlib import import_module

    domain = import_module(f"services.{settings.SERVICE}.domain")
    headings, rows = domain.company_report()
    writer = csv.writer(stream)
    writer.writerow(headings)
    for row in rows.iterator(chunk_size=500):
        writer.writerow([spreadsheet_value(value) for value in row])


@require_GET
def export_file(request, *, report=False):
    scope = current.get()
    if scope.company_id == LEGACY_ID or not scope.grants.get(settings.SERVICE):
        raise PermissionDenied
    binary = TemporaryFile(mode="w+b")
    try:
        stream = TextIOWrapper(binary, encoding="utf-8", newline="")
        try:
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if report:
                    write_report(stream)
                else:
                    write_snapshot(stream)
        finally:
            stream.detach()
        binary.seek(0)
        return FileResponse(
            binary, content_type="text/csv; charset=utf-8" if report else "application/x-ndjson"
        )
    except BaseException:
        binary.close()
        raise
