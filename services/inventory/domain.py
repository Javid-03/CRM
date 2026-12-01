from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404

from suite.resources import Resource
from suite.validation import number, required, rows, validate_attributes, validate_schema

from .models import Balance, Category, Location, Movement, Product


def category_setup(obj):
    obj.schema = obj.schema or []
    validate_schema(obj.schema)
    for attributes in (
        Product.objects.filter(category_id=obj.pk).values_list("attributes", flat=True).iterator()
    ):
        validate_attributes(obj.schema, attributes)


def product_setup(obj):
    category = Category.objects.select_for_update().get(pk=obj.category_id)
    obj.attributes = obj.attributes or {}
    validate_attributes(category.schema, obj.attributes)
    previous = Product.objects.filter(pk=obj.pk).first()
    if previous and any(
        getattr(previous, k) != getattr(obj, k) for k in ("sku", "unit", "category_id", "tracking")
    ):
        raise ValidationError("SKU, unit, category and tracking are fixed once a product is created.")


def location_setup(obj):
    obj.attributes = obj.attributes or {}
    if not isinstance(obj.attributes, dict):
        raise ValidationError("Storage properties must be an object.")


def stock_changes(lines):
    rows(lines, "Stock movements")
    skus = sorted({required(row, "sku") for row in lines})
    products = {p.sku: p for p in Product.objects.select_for_update().filter(sku__in=skus).order_by("sku")}
    changes = defaultdict(Decimal)
    serials = set()
    for row in lines:
        product = products.get(row["sku"])
        if product is None:
            raise ValidationError("Unknown SKU: " + row["sku"])
        quantity = number(row.get("quantity"), 3, Decimal(".001"), name="Quantity")
        lot = row.get("lot") or ""
        if not isinstance(lot, str) or len(lot) > 90 or (product.tracking != "none") != bool(lot.strip()):
            raise ValidationError(f"Supply a lot or serial only for tracked products ({product.sku}).")
        if product.tracking == "serial":
            if quantity != 1:
                raise ValidationError("Serial-tracked movements require one unit per row.")
            serials.add((product.pk, lot))
        source, destination = row.get("from"), row.get("to")
        if source == destination or not (source or destination):
            raise ValidationError("Choose a distinct source or destination location.")
        for code, change in [(source, -quantity), (destination, quantity)]:
            if not code:
                continue
            location = Location.objects.filter(code=code).first()
            if not location:
                raise ValidationError(f"Unknown location: {code}")
            if change > 0:
                ancestor = location
                while ancestor:
                    if ancestor.category_id and ancestor.category_id != product.category_id:
                        raise ValidationError(f"{ancestor.code} does not accept this product category.")
                    ancestor = ancestor.parent
            changes[(product.pk, location.pk, lot)] += change
    return changes, serials


def apply_lines(lines):
    changes, serials = stock_changes(lines)
    for (product_id, location_id, lot), delta in changes.items():
        balance, _ = Balance.objects.get_or_create(product_id=product_id, location_id=location_id, lot=lot)
        balance.quantity += delta
        if balance.quantity < 0:
            raise ValidationError("Insufficient stock at the selected source and lot.")
        balance.save()
    for product_id, serial in serials:
        total = Balance.objects.filter(product_id=product_id, lot=serial).aggregate(n=Sum("quantity"))["n"]
        if total > 1:
            raise ValidationError(f"Serial {serial} is already in stock.")


def manual_movement(obj):
    if obj.reference.lower().startswith(("mes/", "crm/")):
        raise ValidationError("The MES/ and CRM/ prefixes are reserved for integration postings.")
    apply_lines(obj.lines)


resources = {
    "product": Resource(
        Product,
        "Products",
        ("sku", "name", "category", "unit", "hsn", "tracking", "attributes"),
        ("sku", "name", "category", "unit", "tracking"),
        ("name", "sku", "category__name"),
        prepare=product_setup,
        editable=lambda o: True,
        layout={"attributes": {"attributeSource": "category"}},
    ),
    "category": Resource(
        Category,
        "Product categories",
        ("name", "schema"),
        ("name",),
        ("name",),
        editable=lambda c: True,
        prepare=category_setup,
        layout={
            "schema": {
                "schemaBuilder": True,
                "hint": "Define the fields collected for products in this category.",
            }
        },
    ),
    "location": Resource(
        Location,
        "Storage locations",
        ("code", "name", "kind", "parent", "category", "attributes"),
        ("code", "name", "kind", "parent"),
        ("code", "name", "kind"),
        prepare=location_setup,
    ),
    "movement": Resource(
        Movement,
        "Stock movements",
        ("reference", "lines"),
        ("reference", "created"),
        ("reference",),
        prepare=manual_movement,
        layout={
            "lines": {
                "rows": ["sku", "from", "to", "lot", "quantity"],
                "hint": "Receipt: fill To. Issue: fill From. Transfer: fill both. Use storage location codes.",
            }
        },
    ),
    "balance": Resource(
        Balance,
        "Stock balances",
        (),
        ("product", "location", "lot", "quantity"),
        ("product__sku", "location__code", "lot"),
        create=False,
    ),
}


def internal(name, data):
    if name == "product":
        product = get_object_or_404(Product, sku=data.get("sku"))
        return {"name": product.name, "unit": product.unit, "hsn": product.hsn, "tracking": product.tracking}
    if name == "validate-locations":
        with transaction.atomic():
            stock_changes(data["lines"])
        return {"valid": True}
    if name == "validate-stock":
        with transaction.atomic():
            apply_lines(data["lines"])
            transaction.set_rollback(True)
        return {"valid": True}
    if name in ("production", "shipment"):
        ref = ("MES/" if name == "production" else "CRM/") + required(data, "reference")
        with transaction.atomic():
            movement, created = Movement.objects.get_or_create(
                reference=ref, defaults={"lines": data["lines"]}
            )
            if created:
                apply_lines(movement.lines)
            elif movement.lines != data["lines"]:
                raise ValidationError("Stock reference is already linked to different movements.")
        return {"reference": ref}
    raise ValidationError("Unknown operation.")


def company_report():
    return (
        ("SKU", "Product", "Location", "Lot or serial", "Quantity", "Unit"),
        Balance.objects.order_by("product__sku", "location__code", "lot").values_list(
            "product__sku", "product__name", "location__code", "lot", "quantity", "product__unit"
        ),
    )


def summary():
    return {"value": Product.objects.count(), "label": "Catalog products"}
