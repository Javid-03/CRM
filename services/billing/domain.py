import base64
import json
import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from suite.company import active_company
from suite.resources import Resource
from suite.transport import peer
from suite.validation import number, required

from . import india
from .models import Invoice, Payment, Seller, Series


def configured_seller():
    company = active_company()
    if not company.gstin:
        return None
    seller, _ = Seller.objects.update_or_create(
        gstin=company.gstin,
        defaults={
            "name": company.legal_name,
            "address": company.registered_address,
            "state_code": company.gstin[:2],
            "requires_irp": company.requires_irp,
        },
    )
    return seller


def invoice_seller(obj):
    selected = Seller.objects.select_for_update().get(pk=obj.seller_id) if obj.seller_id else None
    if selected and selected.gstin != active_company().gstin:
        return selected
    seller = configured_seller()
    if seller is None:
        raise ValidationError("Select a seller registration or configure the company's GSTIN and address.")
    return seller


def issue(obj):
    order = peer("crm", "order", {"reference": obj.order})
    seller = invoice_seller(obj)
    obj.seller = seller
    if seller.gstin == order["buyer"]["gstin"]:
        raise ValidationError("Supplier and recipient GSTIN must differ.")
    obj.issued = timezone.localdate()
    if obj.due < obj.issued:
        raise ValidationError("Due date must be on or after the issue date.")
    year = india.financial_year(obj.issued)
    series, _ = Series.objects.select_for_update().get_or_create(seller=seller, year=year)
    series.last += 1
    if series.last > 99999999:
        raise ValidationError("Fiscal year invoice series exhausted.")
    series.save()
    obj.number = f"{year % 100:02d}{(year + 1) % 100:02d}/{series.last:08d}"
    lines, totals = india.calculate(order["lines"], seller.state_code, obj.place)
    obj.document = {
        "brand": active_company().invoice_brand(),
        "seller": {
            "name": seller.name,
            "address": seller.address,
            "gstin": seller.gstin,
            "state": seller.state_code,
        },
        "buyer": order["buyer"],
        "delivery_address": order["delivery_address"],
        "lines": lines,
        "totals": totals,
        "reverse_charge": False,
    }
    obj.total = Decimal(totals["total"])
    if obj.total >= Decimal("1e20"):
        raise ValidationError("Invoice exceeds the maximum supported value.")
    obj.status = (
        "Awaiting IRP"
        if seller.requires_irp and order["buyer"]["gstin"]
        else ("Paid" if not obj.total else "Issued")
    )


def register_irp(obj, data):
    irn = str(data.get("irn", "")).strip().lower()
    qr = str(data.get("signed_qr", "")).strip()
    if not re.fullmatch("[a-f0-9]{64}", irn) or len(qr) > 2800 or qr.count(".") != 2:
        raise ValidationError("Supply the IRN and signed QR token from your verified IRP response.")
    try:
        segment = qr.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
        record = json.loads(payload["data"])
        if (
            record["Irn"].lower() != irn
            or record["DocNo"] != obj.number
            or record["SellerGstin"] != obj.document["seller"]["gstin"]
            or record["BuyerGstin"] != obj.document["buyer"]["gstin"]
            or Decimal(str(record["TotInvVal"])) != obj.total
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        raise ValidationError("The signed QR payload does not match this invoice.")
    obj.irn, obj.signed_qr = irn, qr
    obj.status = "Issued" if obj.total else "Paid"
    obj.save()


def pay(obj, data):
    amount = number(
        data.get("amount"), minimum=Decimal(".01"), maximum=Decimal("99999999999999999999"), name="Payment"
    )
    ref, method = required(data, "reference"), required(data, "method")
    if len(ref) > 120 or len(method) > 40:
        raise ValidationError("Use a payment reference up to 120 characters and method up to 40.")
    previous = obj.payment_set.filter(reference=ref).first()
    if previous:
        if previous.amount != amount or previous.method != method:
            raise ValidationError("This payment reference was used with different details.")
        return
    if obj.paid + amount > obj.total:
        raise ValidationError("Payment exceeds the outstanding balance.")
    Payment.objects.create(invoice=obj, reference=ref, amount=amount, method=method)
    obj.paid += amount
    obj.status = "Paid" if obj.paid == obj.total else "Part paid"
    obj.save()


resources = {
    "invoice": Resource(
        Invoice,
        "Invoices",
        ("order", "seller", "place", "due"),
        ("number", "order", "status", "total", "paid", "due"),
        ("number", "order", "status"),
        prepare=issue,
        actions={
            "register": ("Attach verified IRP response", lambda o: o.status == "Awaiting IRP", register_irp),
            "payment": ("Record payment", lambda o: o.status in ("Issued", "Part paid", "Paid"), pay),
        },
        details=("issued", "document", "market", "currency", "irn", "signed_qr"),
    ),
    "payment": Resource(
        Payment,
        "Payments",
        (),
        ("reference", "invoice", "amount", "method", "created"),
        ("reference", "invoice__number", "method"),
        create=False,
    ),
    "seller": Resource(
        Seller,
        "Seller registrations",
        ("name", "gstin", "address", "state_code", "requires_irp"),
        ("name", "gstin", "state_code", "requires_irp"),
        ("name", "gstin"),
        editable=lambda o: o.gstin != active_company().gstin,
    ),
}

action_fields = {"register": ["irn", "signed_qr"], "payment": ["reference", "amount", "method"]}


def company_report():
    from django.db.models import F

    return (
        (
            "Invoice",
            "Seller GSTIN",
            "Sales order",
            "Issued",
            "Due",
            "Status",
            "Currency",
            "Total",
            "Paid",
            "Balance",
        ),
        Invoice.objects.order_by("issued", "seller__gstin", "number").values_list(
            "number",
            "seller__gstin",
            "order",
            "issued",
            "due",
            "status",
            "currency",
            "total",
            "paid",
            F("total") - F("paid"),
        ),
    )


def summary():
    from django.db.models import F, Sum

    value = Invoice.objects.exclude(status="Awaiting IRP").aggregate(v=Sum(F("total") - F("paid")))["v"] or 0
    return {"value": str(value), "label": "Outstanding receivables", "currency": "INR"}
