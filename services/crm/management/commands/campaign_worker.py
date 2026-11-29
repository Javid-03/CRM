import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from services.crm.marketing import process_one


class Command(BaseCommand):
    help = "Dispatch due CRM campaign steps. Use --once to drain currently due work."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            if not process_one():
                if options["once"]:
                    return
                time.sleep(10)
