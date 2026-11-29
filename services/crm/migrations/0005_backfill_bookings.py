from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations
from django.db.models import OuterRef, Subquery


def backfill(apps, schema_editor):
    orders = apps.get_model("crm","Order").objects.using(schema_editor.connection.alias)
    events = apps.get_model("suite","Event").objects.using(schema_editor.connection.alias)
    confirmation = events.filter(record_id=OuterRef("pk"),resource="order",description__startswith="Confirm order ·").order_by("created")
    for order in orders.annotate(confirmation=Subquery(confirmation.values("created")[:1])).iterator():
        taxable = sum((Decimal(line["quantity"])*Decimal(line["price"])*(1-Decimal(line.get("discount") or 0)/100)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP) for line in order.lines)
        confirmed = (order.confirmation or order.created) if order.status != "Quotation" else None
        orders.filter(pk=order.pk).update(net_value=taxable,confirmed_at=confirmed)


class Migration(migrations.Migration):
    dependencies = [("crm","0004_opportunity_contact_alter_activity_account_and_more"),("suite","0001_initial")]
    operations = [migrations.RunPython(backfill,migrations.RunPython.noop)]
