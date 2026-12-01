from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from suite.resources import Resource
from suite.transport import peer
from suite.validation import number, required, rows

from .models import Downtime, Operation, Recipe, WorkCenter, WorkOrder


def validate_recipe(obj):
    peer("inventory", "product", {"sku": obj.sku})
    rows(obj.components, "Components")
    seen = {obj.sku}
    components = []
    for row in obj.components:
        sku = required(row, "sku")
        if sku in seen:
            raise ValidationError("Each component must be unique and different from the output SKU.")
        seen.add(sku)
        peer("inventory", "product", {"sku": sku})
        qty = number(row.get("quantity"), 3, Decimal(".001"), name="Component quantity")
        components.append({"sku": sku, "quantity": str(qty)})
    obj.components = components
    obj.routing = obj.routing or []
    if obj.routing:
        rows(obj.routing, "Operation sequence")
        obj.routing = [{"operation": required(row, "operation")} for row in obj.routing]


def validate_order(obj):
    if obj.sales_order:
        order = peer("crm", "order", {"reference": obj.sales_order})
        if obj.recipe.sku not in {line["sku"] for line in order["lines"]}:
            raise ValidationError("The sales order does not include the BOM output SKU.")
    rows(obj.allocations, "Material sources")
    needs = {line["sku"]: Decimal(line["quantity"]) * obj.planned for line in obj.recipe.components}
    for line in obj.allocations:
        sku = required(line, "sku")
        required(line, "location")
        if sku not in needs:
            raise ValidationError(f"{sku} is not part of this BOM.")
        needs[sku] -= number(line.get("quantity"), 3, Decimal(".001"), name="Allocated quantity")
    if any(needs.values()):
        raise ValidationError(
            "Allocate exactly the BOM quantity per unit multiplied by planned output for each component."
        )
    obj.good = obj.planned
    peer("inventory", "validate-locations", {"lines": production_lines(obj)})
    obj.good = 0


def start(obj, data):
    Operation.objects.bulk_create(
        [
            Operation(order=obj, sequence=n, name=row["operation"])
            for n, row in enumerate(obj.recipe.routing, 1)
        ]
    )
    obj.started = timezone.now()
    obj.status = "Running"
    obj.save()


def pause(obj, data):
    Downtime.objects.create(order=obj, reason=required(data, "reason"))
    obj.status = "Paused"
    obj.save()


def resume(obj, data):
    obj.downtime_set.filter(ended=None).update(ended=timezone.now())
    obj.status = "Running"
    obj.save()


def inspect(obj, data):
    if obj.operation_set.filter(completed=None).exists():
        raise ValidationError("Complete the remaining routing operations before inspection.")
    obj.good = number(data.get("good"), 3, name="Accepted quantity")
    obj.scrap = number(data.get("scrap"), 3, name="Scrap quantity")
    if obj.good + obj.scrap != obj.planned:
        raise ValidationError("Accepted quantity plus scrap must equal the planned quantity.")
    obj.inspection = required(data, "inspection")
    peer("inventory", "validate-stock", {"lines": production_lines(obj)})
    obj.status = "Inspected"
    obj.save()


def production_lines(obj):
    lines = [
        {"sku": a["sku"], "from": a["location"], "lot": a.get("lot", ""), "quantity": str(a["quantity"])}
        for a in obj.allocations
    ]
    if obj.good:
        lines.append(
            {"sku": obj.recipe.sku, "to": obj.destination, "lot": obj.lot, "quantity": str(obj.good)}
        )
    return lines


def finish(obj, data):
    peer("inventory", "production", {"reference": str(obj.pk), "lines": production_lines(obj)})
    obj.status = "Completed"
    obj.finished = timezone.now()
    obj.save()


def advance(obj, data):
    step = obj.operation_set.filter(completed=None).order_by("sequence").first()
    if not step or str(step.sequence) != str(data.get("sequence")):
        raise ValidationError("Enter the next open operation sequence number.")
    step.operator = required(data, "operator")
    if len(step.operator) > 120:
        raise ValidationError("Operator name exceeds 120 characters.")
    step.completed = timezone.now()
    step.save()


resources = {
    "workorder": Resource(
        WorkOrder,
        "Work orders",
        (
            "reference",
            "sales_order",
            "recipe",
            "center",
            "scheduled",
            "planned",
            "allocations",
            "destination",
            "lot",
        ),
        ("reference", "center", "status", "planned", "scheduled"),
        ("reference", "status", "center__code", "sales_order"),
        actions={
            "start": ("Start production", lambda o: o.status == "Planned", start),
            "pause": ("Record downtime", lambda o: o.status == "Running", pause),
            "resume": ("Resume production", lambda o: o.status == "Paused", resume),
            "advance": (
                "Complete operation",
                lambda o: o.status == "Running" and o.operation_set.filter(completed=None).exists(),
                advance,
            ),
            "inspect": ("Record inspection", lambda o: o.status == "Running", inspect),
            "finish": ("Post production", lambda o: o.status == "Inspected", finish),
        },
        editable=lambda o: o.status == "Planned",
        prepare=validate_order,
        details=("good", "scrap", "inspection", "started", "finished"),
        layout={
            "allocations": {
                "rows": ["sku", "location", "lot", "quantity"],
                "hint": "Allocate each BOM component across source locations and lots for the full planned run.",
            }
        },
    ),
    "workcenter": Resource(
        WorkCenter,
        "Work centers",
        ("code", "name", "area"),
        ("code", "name", "area"),
        ("code", "name", "area"),
    ),
    "recipe": Resource(
        Recipe,
        "Bills of materials",
        ("reference", "sku", "components", "routing"),
        ("reference", "sku"),
        ("reference", "sku"),
        prepare=validate_recipe,
        layout={
            "routing": {"rows": ["operation"], "hint": "Add routing steps in production order."},
            "components": {
                "rows": ["sku", "quantity"],
                "hint": "Enter material quantities required to make one unit of the output SKU.",
            },
        },
    ),
    "downtime": Resource(
        Downtime,
        "Downtime log",
        (),
        ("order", "reason", "started", "ended"),
        ("reason", "order__reference"),
        create=False,
    ),
    "operation": Resource(
        Operation,
        "Routing operations",
        (),
        ("order", "sequence", "name", "operator", "completed"),
        ("order__reference", "name", "operator"),
        create=False,
    ),
}

action_fields = {
    "pause": ["reason"],
    "advance": ["sequence", "operator"],
    "inspect": ["good", "scrap", "inspection"],
}


def company_report():
    return (
        ("Work order", "Work center", "Output SKU", "Scheduled", "Status", "Planned", "Accepted", "Scrap"),
        WorkOrder.objects.order_by("scheduled", "reference").values_list(
            "reference", "center__code", "recipe__sku", "scheduled", "status", "planned", "good", "scrap"
        ),
    )


def summary():
    return {
        "value": WorkOrder.objects.filter(status__in=["Running", "Paused", "Inspected"]).count(),
        "label": "Active work orders",
    }
