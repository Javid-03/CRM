import os
from django.db import migrations


def adopt(apps, schema_editor):
    alias = schema_editor.connection.alias
    users = apps.get_model("auth", "User").objects.using(alias)
    candidates = users.filter(is_superuser=True)
    if not candidates.exists():
        return
    if candidates.count() == 1:
        owner = candidates.get()
    else:
        name = os.getenv("PLATFORM_OWNER_USERNAME")
        owner = candidates.filter(username=name, is_active=True).first() if name else None
        if owner is None:
            raise RuntimeError(
                "Multiple superusers exist. Set PLATFORM_OWNER_USERNAME to the exact active owner login, then rerun migrate."
            )
    apps.get_model("identity", "PlatformOwner").objects.using(alias).create(pk=1, user_id=owner.pk)
    delegates = apps.get_model("identity", "Delegation").objects.using(alias)
    for user in candidates.exclude(pk=owner.pk):
        delegates.create(user_id=user.pk, modules=[])
        users.filter(pk=user.pk).update(is_superuser=False, is_staff=False)


class Migration(migrations.Migration):
    dependencies = [("identity", "0001_initial")]
    operations = [migrations.RunPython(adopt, migrations.RunPython.noop)]
