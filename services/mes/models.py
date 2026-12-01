from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from suite.models import Record
from suite.validation import CODE


class WorkCenter(Record):
    code = models.CharField(max_length=40, validators=[CODE])
    name = models.CharField(max_length=120)
    area = models.CharField(max_length=120)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "code"], name="mes_workcenter_key")]

    def __str__(self):
        return self.code


class Recipe(Record):
    reference = models.CharField("BOM revision", max_length=60)
    sku = models.CharField("Output SKU", max_length=60)
    components = models.JSONField()
    routing = models.JSONField("Operation sequence", default=list, blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "reference"], name="mes_recipe_key")]

    def __str__(self):
        return self.reference


class WorkOrder(Record):
    reference = models.CharField("Work order", max_length=60, validators=[CODE])
    sales_order = models.CharField("Confirmed sales order", max_length=40, blank=True)
    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT)
    center = models.ForeignKey(WorkCenter, on_delete=models.PROTECT)
    scheduled = models.DateField()
    planned = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal(".001"))]
    )
    allocations = models.JSONField("Material sources")
    destination = models.CharField("Output location code", max_length=60)
    lot = models.CharField("Output lot / serial", max_length=90, blank=True)
    status = models.CharField(max_length=16, default="Planned", editable=False)
    good = models.DecimalField(max_digits=12, decimal_places=3, default=0, editable=False)
    scrap = models.DecimalField(max_digits=12, decimal_places=3, default=0, editable=False)
    inspection = models.TextField(blank=True, editable=False)
    started = models.DateTimeField(null=True, editable=False)
    finished = models.DateTimeField(null=True, editable=False)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "reference"], name="mes_workorder_key")]

    def __str__(self):
        return self.reference


class Downtime(Record):
    order = models.ForeignKey(WorkOrder, on_delete=models.PROTECT)
    reason = models.CharField(max_length=200)
    started = models.DateTimeField(auto_now_add=True)
    ended = models.DateTimeField(null=True)

    def __str__(self):
        return self.reason


class Operation(Record):
    order = models.ForeignKey(WorkOrder, on_delete=models.PROTECT)
    sequence = models.PositiveIntegerField()
    name = models.CharField(max_length=200)
    completed = models.DateTimeField(null=True)
    operator = models.CharField(max_length=120, blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["order", "sequence"], name="operation_sequence")]

    def __str__(self):
        return f"{self.sequence}. {self.name}"
