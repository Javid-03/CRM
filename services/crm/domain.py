from decimal import Decimal

from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from suite.resources import Resource
from suite.transport import peer
from suite.validation import money, number, required, rows

from . import marketing, support
from .models import (
    Account,
    Activity,
    Campaign,
    Case,
    Contact,
    Delivery,
    Opportunity,
    Order,
    Segment,
)


def change(field, value):
    def apply(obj, data):
        setattr(obj, field, value)
        obj.save()

    return apply


def prepare_order(order):
    rows(order.lines, "Order lines")
    cleaned = []
    for line in order.lines:
        sku = required(line, "sku")
        product = peer("inventory", "product", {"sku": sku})
        cleaned.append(
            {
                "sku": sku,
                "description": product["name"],
                "unit": product["unit"],
                "hsn": product["hsn"],
                "quantity": str(number(line.get("quantity"), 3, minimum=Decimal(".001"), name="Quantity")),
                "price": str(number(line.get("price"), name="Unit price")),
                "discount": str(number(line.get("discount") or 0, maximum=100, name="Discount percent")),
                "gst": str(number(line.get("gst"), maximum=100, name="GST rate")),
                "cess": str(number(line.get("cess") or 0, maximum=100, name="Cess rate")),
            }
        )
    order.lines = cleaned
    order.net_value = sum(
        money(Decimal(line["price"]) * Decimal(line["quantity"]) * (1 - Decimal(line["discount"]) / 100))
        for line in cleaned
    )


def confirm(order, data):
    a = order.account
    order.buyer = {"name": a.name, "address": a.billing_address, "state": a.state_code, "gstin": a.gstin}
    order.status = "Confirmed"
    order.confirmed_at = timezone.now()
    if order.contact_id:
        Contact.objects.filter(pk=order.contact_id).update(lifecycle="Customer", updated=timezone.now())
    order.save()


def prepare_dispatch(order, data):
    from collections import defaultdict

    remaining = defaultdict(Decimal)
    for line in order.lines:
        remaining[line["sku"]] += Decimal(line["quantity"])
    allocations = data.get("allocations")
    rows(allocations, "Dispatch allocations")
    moves = []
    for line in allocations:
        sku = required(line, "sku")
        qty = number(line.get("quantity"), 3, Decimal(".001"), name="Quantity")
        remaining[sku] -= qty
        moves.append(
            {
                "sku": sku,
                "from": required(line, "location"),
                "lot": line.get("lot") or "",
                "quantity": str(qty),
            }
        )
    if any(remaining.values()):
        raise ValidationError("Dispatch allocations must match every ordered quantity.")
    peer("inventory", "validate-stock", {"lines": moves})
    order.dispatch = moves
    order.status = "Ready to ship"
    order.save()


def ship(order, data):
    peer("inventory", "shipment", {"reference": str(order.pk), "lines": order.dispatch})
    order.status = "Shipped"
    order.save()


def always(obj):
    return True


def prepare_contact(person):
    person.lifecycle = person.lifecycle or "Prospect"
    previous = Contact.objects.filter(pk=person.pk).first()
    if previous and previous.email.lower() != person.email.lower():
        person.email_opt_in = False
    if previous and not previous.account_id and person.account_id:
        person.activity_set.filter(account__isnull=True).update(
            account_id=person.account_id, updated=timezone.now()
        )
    elif (
        previous
        and previous.account_id != person.account_id
        and any(
            relation.exists()
            for relation in (person.case_set, person.activity_set, person.order_set, person.opportunity_set)
        )
    ):
        raise ValidationError(
            "This contact has account-linked history. Create a new contact for the other account."
        )


def resolve_case(obj, data):
    obj.resolution = required(data, "resolution")
    obj.status = "Resolved"
    obj.save()


resources = {
    "account": Resource(
        Account,
        "Accounts",
        ("name", "billing_address", "state_code", "gstin"),
        ("name", "state_code", "gstin"),
        ("name", "gstin"),
        editable=always,
    ),
    "contact": Resource(
        Contact,
        "Contacts",
        (
            "name",
            "account",
            "email",
            "phone",
            "lifecycle",
            "interests",
            "preferred_channel",
            "email_opt_in",
            "portal_user_id",
        ),
        ("name", "account", "email", "phone"),
        ("name", "email", "account__name", "interests", "lifecycle"),
        prepare=prepare_contact,
        editable=always,
    ),
    "opportunity": Resource(
        Opportunity,
        "Sales pipeline",
        ("name", "account", "contact", "owner", "value", "target"),
        ("name", "account", "stage", "value", "target"),
        ("name", "owner", "stage", "account__name"),
        actions={
            k.lower(): (k, lambda o, prior=prior: o.stage in prior, change("stage", k))
            for k, prior in [
                ("Qualified", ["Lead"]),
                ("Proposal", ["Qualified"]),
                ("Won", ["Proposal"]),
                ("Lost", ["Lead", "Qualified", "Proposal"]),
            ]
        },
        editable=lambda o: o.stage not in ("Won", "Lost"),
    ),
    "activity": Resource(
        Activity,
        "Activities",
        ("subject", "kind", "account", "contact", "opportunity", "owner", "due", "notes"),
        ("subject", "kind", "owner", "due", "status"),
        ("subject", "owner", "account__name"),
        actions={"complete": ("Complete", lambda o: o.status == "Open", change("status", "Done"))},
        editable=lambda o: o.status == "Open",
    ),
    "order": Resource(
        Order,
        "Quotes & orders",
        ("reference", "account", "contact", "opportunity", "campaign", "delivery_address", "lines"),
        ("reference", "account", "status"),
        ("reference", "account__name", "status"),
        actions={
            "confirm": ("Confirm order", lambda o: o.status == "Quotation", confirm),
            "allocate": ("Allocate shipment", lambda o: o.status == "Confirmed", prepare_dispatch),
            "ship": ("Post shipment", lambda o: o.status == "Ready to ship", ship),
        },
        prepare=prepare_order,
        details=("net_value", "confirmed_at"),
        editable=lambda o: o.status == "Quotation",
        layout={
            "campaign": {"hint": "Optional. Credit this order to a launched email campaign."},
            "lines": {
                "rows": ["sku", "quantity", "price", "discount", "gst", "cess"],
                "hint": "Enter the catalog SKU, quantity, INR unit price, discount %, GST % and cess %.",
            },
        },
    ),
    "case": Resource(
        Case,
        "Support cases",
        ("subject", "account", "contact", "owner", "priority", "description"),
        ("subject", "account", "owner", "priority", "status"),
        ("subject", "account__name", "owner", "status"),
        actions={
            "begin": ("Begin investigation", lambda o: o.status == "Open", change("status", "Investigating")),
            "resolve": ("Resolve case", lambda o: o.status != "Resolved", resolve_case),
            "reply": ("Log customer-visible reply", lambda o: o.status != "Resolved", support.staff_reply),
        },
        editable=lambda o: o.status != "Resolved",
        details=("resolution", "rating", "feedback"),
    ),
    "segment": Resource(
        Segment,
        "Audience segments",
        ("name", "lifecycle", "interest", "state_code"),
        ("name", "lifecycle", "interest", "state_code"),
        ("name", "interest"),
        editable=always,
    ),
    "campaign": Resource(
        Campaign,
        "Campaigns",
        ("name", "segment", "mode", "cost", "steps"),
        ("name", "segment", "mode", "status", "cost"),
        ("name", "status"),
        editable=lambda c: c.status == "Draft",
        prepare=marketing.sequence,
        layout={
            "steps": {
                "rows": ["delay_days", "subject", "body"],
                "hint": "Delay in days from enrollment or the previous step. Use {name} in the message to insert the contact name.",
            }
        },
        actions={
            "launch": ("Launch campaign", lambda c: c.status == "Draft", marketing.launch),
            "pause": ("Pause campaign", lambda c: c.status == "Running", change("status", "Paused")),
            "resume": ("Resume campaign", lambda c: c.status == "Paused", change("status", "Running")),
        },
    ),
    "delivery": Resource(
        Delivery,
        "Campaign deliveries",
        (),
        ("subject", "campaign", "contact", "step", "due", "status"),
        ("address", "subject", "campaign__name", "status"),
        details=("address", "body", "note"),
        create=False,
        actions={
            "reconcile": ("Reconcile email delivery", lambda d: d.status == "Review", marketing.reconcile)
        },
    ),
}


def internal(name, data):
    if name == "customer-portal":
        return support.portal(data)
    if name == "unsubscribe":
        marketing.unsubscribe(data.get("token", ""))
        return {"ok": True}
    if name != "order":
        raise ValidationError("Unknown lookup.")
    order = get_object_or_404(
        Order, reference=data.get("reference"), status__in=["Confirmed", "Ready to ship", "Shipped"]
    )
    return {
        "reference": order.reference,
        "buyer": order.buyer,
        "delivery_address": order.delivery_address,
        "lines": order.lines,
    }


action_fields = {
    "reply": [
        {
            "name": "channel",
            "label": "Channel",
            "choices": [[s, s] for s in ("Portal", "Call", "Chat", "Email")],
            "required": True,
        },
        {"name": "body", "label": "Customer-visible message", "type": "TextField", "required": True},
    ],
    "reconcile": [
        {
            "name": "outcome",
            "label": "Provider outcome",
            "choices": [[s, s] for s in ("Accepted", "Retry", "Skip")],
            "required": True,
        }
    ],
    "resolve": ["resolution"],
    "allocate": [
        {
            "name": "allocations",
            "label": "Shipment allocations",
            "required": True,
            "rows": ["sku", "location", "lot", "quantity"],
            "hint": "Choose locations and lots for the ordered quantities.",
        }
    ],
}


def company_report():
    return (
        ("Order", "Customer", "Status", "Confirmed at", "Net sales (INR)"),
        Order.objects.exclude(status="Quotation")
        .order_by("confirmed_at", "reference")
        .values_list("reference", "account__name", "status", "confirmed_at", "net_value"),
    )


def summary():
    return {
        "value": Opportunity.objects.exclude(stage__in=["Won", "Lost"]).count(),
        "label": "Open opportunities",
        "breakdown": {
            stage: Opportunity.objects.filter(stage=stage).count()
            for stage in ("Lead", "Qualified", "Proposal", "Won", "Lost")
        },
    }
