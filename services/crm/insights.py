from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from suite.validation import money

from .models import Activity, Campaign, Case, Delivery, Opportunity, Order

WEIGHTS = {"Lead": Decimal(".10"), "Qualified": Decimal(".50"), "Proposal": Decimal(".80")}


def reports():
    today = timezone.localdate()
    months = [today.replace(day=1)]
    for _ in range(6):
        months.insert(0, (months[0] - timedelta(days=1)).replace(day=1))
    bookings = Order.objects.exclude(status="Quotation")
    totals = defaultdict(Decimal)
    buyers = defaultdict(set)
    counts = defaultdict(int)
    monthly = (
        bookings.filter(confirmed_at__date__gte=months[0])
        .annotate(month=TruncMonth("confirmed_at"))
        .values("month", "account_id")
        .annotate(value=Sum("net_value"), orders=Count("pk"))
        .order_by()
    )
    for row in monthly:
        key = row["month"].date()
        totals[key] += row["value"]
        buyers[key].add(row["account_id"])
        counts[key] += row["orders"]
    trend = []
    for previous, current in zip(months, months[1:]):
        retained = len(buyers[previous] & buyers[current])
        trend.append(
            {
                "month": current.strftime("%Y-%m"),
                "orders": counts[current],
                "bookings": totals[current],
                "buyers": len(buyers[current]),
                "retained": retained,
                "retention": money(Decimal(100) * retained / len(buyers[previous]))
                if buyers[previous]
                else None,
            }
        )
    pipeline = []
    forecast = defaultdict(Decimal)
    for row in (
        Opportunity.objects.values("stage").annotate(deals=Count("pk"), value=Sum("value")).order_by("stage")
    ):
        weight = WEIGHTS.get(row["stage"])
        pipeline.append(
            {
                **row,
                "probability": int(weight * 100) if weight else None,
                "forecast": money(row["value"] * weight) if weight else None,
            }
        )
    for row in (
        Opportunity.objects.filter(stage__in=WEIGHTS)
        .annotate(month=TruncMonth("target"))
        .values("month", "stage")
        .annotate(value=Sum("value"))
        .order_by()
    ):
        key = row["month"].strftime("%Y-%m")
        forecast[key] += row["value"] * WEIGHTS[row["stage"]]
    attributed = {
        r["campaign_id"]: r["value"]
        for r in bookings.filter(campaign__isnull=False)
        .values("campaign_id")
        .annotate(value=Sum("net_value"))
        .order_by()
    }
    accepted = dict(
        Delivery.objects.filter(status="Sent")
        .values("campaign_id")
        .annotate(n=Count("pk"))
        .order_by()
        .values_list("campaign_id", "n")
    )
    campaigns = []
    for c in Campaign.objects.filter(mode="Email").exclude(status="Draft"):
        amount = attributed.get(c.pk, Decimal(0))
        campaigns.append(
            {
                "campaign": c.name,
                "cost": c.cost,
                "bookings": amount,
                "sent": accepted.get(c.pk, 0),
                "roi": money((amount - c.cost) * 100 / c.cost) if c.cost else None,
            }
        )
    return {
        "trend": trend,
        "pipeline": pipeline,
        "campaigns": campaigns,
        "forecast": [{"month": k, "expected": money(v)} for k, v in sorted(forecast.items())],
        "overdue": Activity.objects.filter(status="Open", due__lt=today).count(),
    }


def contact_history(person):
    purchases = Order.objects.filter(contact=person).exclude(status="Quotation")
    return {
        "deals": list(
            Opportunity.objects.filter(contact=person).values("id", "name", "stage", "target", "value")[:100]
        ),
        "purchases": list(purchases.values("id", "reference", "confirmed_at", "net_value", "status")[:100]),
        "interactions": list(
            Activity.objects.filter(contact=person).values("id", "subject", "kind", "notes", "due", "status")[
                :100
            ]
        ),
        "support": list(
            Case.objects.filter(contact=person).values("id", "subject", "status", "rating")[:100]
        ),
        "campaigns": list(Delivery.objects.filter(contact=person).values("subject", "status", "due")[:100]),
    }
