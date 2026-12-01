from django.db import migrations


def convert(apps, schema_editor):
    alias = schema_editor.connection.alias
    companies = apps.get_model("identity", "Organization").objects.using(alias)
    ledger = apps.get_model("identity", "AccessEntry").objects.using(alias)
    for org in companies.iterator():
        upgraded = [name for name, value in org.grants.items() if value == "read"]
        for field in ("grants", "ceiling"):
            values = getattr(org, field)
            setattr(
                org,
                field,
                {
                    s: True
                    for s in ("crm", "inventory", "mes", "billing")
                    if values.get(s) in ("read", "write", True)
                },
            )
        org.save(using=alias, update_fields=["grants", "ceiling"])
        if upgraded:
            ledger.create(
                organization_id=org.pk,
                actor="System migration",
                change="Former view-only subscriptions now have full use: " + ", ".join(upgraded),
            )


class Migration(migrations.Migration):
    dependencies = [("identity", "0003_accessentry_supportrequest_supportmessage")]
    operations = [migrations.RunPython(convert)]
