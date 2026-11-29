from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Print a one-hour setup link for the first workspace administrator."

    def add_arguments(self, parser):
        parser.add_argument("--origin", default="http://127.0.0.1:8100")

    def handle(self, *args, **options):
        from django.contrib.auth.models import User
        from django.core import signing

        from suite.bootstrap import SALT

        if User.objects.exists():
            raise CommandError("The workspace already has a user.")
        token = signing.dumps("first-owner", salt=SALT)
        self.stdout.write(options["origin"].rstrip("/") + "/setup/#" + token)
