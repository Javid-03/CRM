import hashlib
import json
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from django.conf import settings
from django.core import serializers
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction

from suite.company_export import company_rows, domain_models, schema_version
from suite.models import Record
from suite.tenancy import LEGACY_ID, Scope, in_company


class Command(BaseCommand):
    help = "Restore one company's operational data into an empty tenant in this service."

    def add_arguments(self, parser):
        parser.add_argument("archive")
        parser.add_argument("--tenant", type=UUID, required=True)

    def handle(self, *args, **options):
        service = settings.SERVICE
        tenant = options["tenant"]
        if service not in settings.DOMAINS or tenant == LEGACY_ID:
            raise CommandError("Select a domain service and a registered company UUID.")
        try:
            with ZipFile(options["archive"]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                if manifest["format"] != 1 or manifest["company_id"] != str(tenant):
                    raise CommandError("Backup version or company ID does not match.")
                if service not in manifest["services"]:
                    raise CommandError("The backup does not include this service.")
                with (
                    archive.open(service + ".jsonl") as stream,
                    in_company(Scope(tenant)),
                    transaction.atomic(),
                ):
                    count = self.restore(stream, tenant, service, manifest["services"][service])
        except (
            BadZipFile,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IntegrityError,
            serializers.base.DeserializationError,
        ) as exc:
            raise CommandError(f"Restore failed for {service}: {exc}") from exc
        self.stdout.write(f"Restored {count} {service} records for {tenant}.")

    def restore(self, stream, tenant, service, expected):
        first = stream.readline()
        header = json.loads(first)
        if (
            header["format"] != 1
            or header["company_id"] != str(tenant)
            or header["service"] != service
            or header["migrations"] != schema_version()
        ):
            raise CommandError(
                "Archive service, tenant or migration version does not match the recovery database."
            )
        models = {model._meta.label_lower: model for model in domain_models()}
        if any(company_rows(model).exists() for model in models.values()):
            raise CommandError("This company already has records in the target service.")
        digest = hashlib.sha256(first)
        size = len(first)
        count = 0
        for line in stream:
            digest.update(line)
            size += len(line)
            row = json.loads(line)
            model = models[row["model"]]
            if not row.get("pk") or set(row["fields"]) != {
                f.name for f in model._meta.fields if not f.primary_key
            }:
                raise CommandError("Incomplete record in backup.")
            obj = next(serializers.deserialize("python", [row])).object
            if issubclass(model, Record):
                if obj.company_id != tenant:
                    raise CommandError("Record belongs to a different company.")
            else:
                # Fiscal counters are owned by their seller and have installation-local integer keys.
                seller = model._meta.get_field("seller").related_model
                if not seller.objects.filter(pk=obj.seller_id).exists():
                    raise CommandError("Fiscal counter has no seller in this company.")
                obj.pk = None
            obj.save_base(raw=True, force_insert=True)
            count += 1
        if digest.hexdigest() != expected["sha256"] or size != expected["bytes"]:
            raise CommandError("Archive integrity check failed.")
        connection.check_constraints()
        for model in models.values():
            for field in model._meta.fields:
                if field.many_to_one:
                    foreign = (
                        company_rows(model)
                        .filter(**{field.name + "__isnull": False})
                        .exclude(**{field.name + "__company_id": tenant})
                    )
                    if foreign.exists():
                        raise CommandError("A relation crosses the company boundary.")
        return count
