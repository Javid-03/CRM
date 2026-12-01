from django.core.exceptions import ValidationError
from django.db import models

from suite.models import Record
from suite.validation import GSTIN, state


class Seller(Record):
    name = models.CharField("Registered name", max_length=150)
    gstin = models.CharField("GSTIN", max_length=15, validators=[GSTIN])
    address = models.TextField()
    state_code = models.CharField(max_length=2, validators=[state])
    requires_irp = models.BooleanField("Require IRP registration for B2B invoices", default=False)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "gstin"], name="billing_seller_key")]

    def clean(self):
        if self.gstin and self.gstin[:2] != self.state_code:
            raise ValidationError("GSTIN state must match the seller state.")

    def __str__(self):
        return self.name


class Series(models.Model):
    seller = models.ForeignKey(Seller, on_delete=models.PROTECT)
    year = models.PositiveIntegerField()
    last = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["seller", "year"], name="seller_fy")]


class Invoice(Record):
    order = models.CharField("Confirmed sales order", max_length=40)
    seller = models.ForeignKey(
        Seller,
        on_delete=models.PROTECT,
        blank=True,
        help_text="Leave empty to use your configured company GST registration.",
    )
    place = models.CharField("Place of supply (state code)", max_length=2, validators=[state])
    due = models.DateField("Payment due date")
    number = models.CharField(max_length=16, editable=False)
    issued = models.DateField(editable=False)
    status = models.CharField(max_length=20, editable=False)
    market = models.CharField(max_length=5, default="IN", editable=False)
    currency = models.CharField(max_length=3, default="INR", editable=False)
    document = models.JSONField(editable=False)
    total = models.DecimalField(max_digits=22, decimal_places=2, editable=False)
    paid = models.DecimalField(max_digits=22, decimal_places=2, default=0, editable=False)
    irn = models.CharField(max_length=64, blank=True, editable=False)
    signed_qr = models.TextField(blank=True, editable=False)

    class Meta(Record.Meta):
        constraints = [
            models.UniqueConstraint(fields=["company_id", "order"], name="billing_invoice_key"),
            models.UniqueConstraint(fields=["seller", "number"], name="issuer_invoice_no"),
        ]

    def __str__(self):
        return self.number


class Payment(Record):
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT)
    reference = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=22, decimal_places=2)
    method = models.CharField(max_length=40)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["invoice", "reference"], name="payment_reference")]

    def __str__(self):
        return self.reference
