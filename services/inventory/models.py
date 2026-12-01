from django.db import models

from suite.models import Record
from suite.validation import CODE, HSN


class Category(Record):
    name = models.CharField(max_length=120)
    schema = models.JSONField("Product fields", default=list, blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "name"], name="inventory_category_key")]

    def __str__(self):
        return self.name


class Product(Record):
    sku = models.CharField("SKU", max_length=60, validators=[CODE])
    name = models.CharField(max_length=150)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    unit = models.CharField("Base unit", max_length=20)
    hsn = models.CharField("HSN/SAC", max_length=8, validators=[HSN])
    tracking = models.CharField(max_length=10, choices=[(x, x.title()) for x in ("none", "lot", "serial")])
    attributes = models.JSONField(default=dict, blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "sku"], name="inventory_product_key")]

    def __str__(self):
        return f"{self.sku} · {self.name}"


class Location(Record):
    code = models.CharField(max_length=60, validators=[CODE])
    name = models.CharField(max_length=120)
    kind = models.CharField(
        "Location type", max_length=60, help_text="For example, warehouse, cold room, rack or bin."
    )
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    category = models.ForeignKey(
        Category, verbose_name="Permitted product category", null=True, blank=True, on_delete=models.PROTECT
    )
    attributes = models.JSONField("Storage properties", default=dict, blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "code"], name="inventory_location_key")]

    def __str__(self):
        return self.code


class Balance(Record):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    lot = models.CharField("Lot / serial", max_length=90, blank=True)
    quantity = models.DecimalField(max_digits=19, decimal_places=3, default=0)

    class Meta(Record.Meta):
        constraints = [
            models.UniqueConstraint(fields=["product", "location", "lot"], name="stock_bucket"),
            models.CheckConstraint(condition=models.Q(quantity__gte=0), name="stock_nonnegative"),
        ]

    def __str__(self):
        return f"{self.product.sku} @ {self.location.code}"


class Movement(Record):
    reference = models.CharField(max_length=120, validators=[CODE])
    lines = models.JSONField()

    class Meta(Record.Meta):
        constraints = [
            models.UniqueConstraint(fields=["company_id", "reference"], name="inventory_movement_key")
        ]

    def __str__(self):
        return self.reference
