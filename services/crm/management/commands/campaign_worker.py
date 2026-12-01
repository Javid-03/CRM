import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import Q
from django.utils import timezone

from services.crm.marketing import process_one
from services.crm.models import Delivery
from suite.tenancy import LEGACY_ID, Scope, in_company
from suite.transport import DependencyError, call


def dispatch_due():
    now = timezone.now()
    tenants = list(
        Delivery._base_manager.filter(
            Q(status="Queued", due__lte=now, campaign__status="Running")
            | Q(status="Sending", updated__lt=now - timedelta(minutes=10))
        )
        .order_by()
        .values_list("company_id", flat=True)
        .distinct()
    )
    worked = False
    for tenant in tenants:
        scope = Scope(tenant)
        if tenant != LEGACY_ID:
            try:
                with in_company(scope):
                    policy, status = call("gateway", "/internal/campaign-policy")
            except DependencyError:
                continue
            if status != 200 or not policy.get("enabled"):
                continue
            scope = Scope(tenant, policy["name"], {"crm": "write"})
        with in_company(scope):
            if process_one():
                worked = True
    return worked


class Command(BaseCommand):
    help = "Dispatch due CRM campaign steps. Use --once to drain currently due work."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            if not dispatch_due():
                if options["once"]:
                    return
                time.sleep(10)
