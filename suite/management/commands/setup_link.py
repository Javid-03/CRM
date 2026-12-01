import os

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Print a one-hour setup link for the first workspace administrator."

    def add_arguments(self, parser):
        parser.add_argument("--origin", default="http://127.0.0.1:" + os.getenv("WORKSPACE_PORT", "8100"))

    def handle(self, *args, **options):
        from django.core import signing

        from services.identity.models import PlatformOwner
        from suite.bootstrap import SALT

        if PlatformOwner.objects.exists():
            raise CommandError("The platform already has an owner.")
        token = signing.dumps("first-owner", salt=SALT)
        self.stdout.write(options["origin"].rstrip("/") + "/setup/#" + token)
