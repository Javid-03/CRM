from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create read and write groups for each service in the gateway database."

    def handle(self, *args, **kwargs):
        from django.conf import settings
        from django.contrib.auth.models import Group

        for name in settings.DOMAINS:
            for role in ("read", "write"):
                Group.objects.get_or_create(name=f"{name}.{role}")
