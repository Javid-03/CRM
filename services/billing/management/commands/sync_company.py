from django.core.management.base import BaseCommand

from services.billing.domain import configured_seller


class Command(BaseCommand):
    help = "Apply the company profile to its primary GST seller registration."

    def handle(self, *args, **options):
        configured_seller()
