from django.contrib.auth.management.commands.createsuperuser import Command as CreateSuperuser
from django.contrib.auth.models import Group, User
from django.core.management.base import CommandError
from django.db import transaction

from services.identity.models import PlatformOwner


class Command(CreateSuperuser):
    help = "Create the single platform owner."

    def handle(self, *args, **options):
        with transaction.atomic():
            Group.objects.get_or_create(name="crm.write")
            Group.objects.select_for_update().get(name="crm.write")
            if PlatformOwner.objects.exists():
                raise CommandError(
                    "The platform already has an owner. Create subadmins from the owner console."
                )
            super().handle(*args, **options)
            owner = User.objects.filter(is_superuser=True).order_by("pk").first()
            if owner:
                PlatformOwner.objects.create(user=owner)
