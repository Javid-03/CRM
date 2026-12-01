"""Company context for domain operations and authenticated inter-service calls."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import UUID

from django.db import models

LEGACY_ID = UUID(int=0)


@dataclass(frozen=True)
class Scope:
    company_id: UUID = LEGACY_ID
    name: str = ""
    grants: dict = field(default_factory=dict)


current = ContextVar("company_scope", default=Scope())


def company_id():
    return current.get().company_id


@contextmanager
def in_company(scope):
    token = current.set(scope)
    try:
        yield
    finally:
        current.reset(token)


class CompanyManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(company_id=company_id())
