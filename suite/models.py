import uuid

from django.db import models

from .tenancy import CompanyManager, company_id


class Record(models.Model):
    company_id = models.UUIDField(default=company_id, editable=False, db_index=True)
    objects = CompanyManager()
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-created"]


class Event(Record):
    actor = models.CharField(max_length=150)
    resource = models.CharField(max_length=50)
    record_id = models.UUIDField()
    description = models.CharField(max_length=300)
