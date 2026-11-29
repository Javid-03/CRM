from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from django.views.decorators.http import require_GET

from suite.resources import api

from .insights import contact_history, reports
from .models import Account, Activity, Case, Contact, Opportunity, Order, Segment


@require_GET
def analytics(request):
    return JsonResponse(reports())


@api
@require_GET
def history(request, pk):
    return JsonResponse(contact_history(get_object_or_404(Contact, pk=pk)))


@api
@require_GET
def account_history(request, pk):
    account = get_object_or_404(Account, pk=pk)
    orders = Order.objects.filter(account=account).exclude(status="Quotation")
    return JsonResponse(
        {
            "purchases": list(orders.values("id", "reference", "confirmed_at", "net_value", "status")[:100]),
            "interactions": list(account.activity_set.values("id", "subject", "kind", "due", "status")[:100]),
        }
    )


@api
@require_GET
def deal_history(request, pk):
    deal = get_object_or_404(Opportunity, pk=pk)
    return JsonResponse(
        {
            "quotes": list(deal.order_set.values("id", "reference", "net_value", "status")[:100]),
            "followups": list(
                Activity.objects.filter(opportunity=deal)
                .order_by("due")
                .values("id", "subject", "owner", "due", "status")[:100]
            ),
        }
    )


@api
@require_GET
def conversation(request, pk):
    case = get_object_or_404(Case, pk=pk)
    return JsonResponse(
        {"messages": list(case.messages.order_by("created").values("channel", "sender", "body", "created"))}
    )


@api
@require_GET
def audience(request, pk):
    people = get_object_or_404(Segment, pk=pk).audience()
    return JsonResponse(
        {"count": people.count(), "items": list(people.values("name", "email", "lifecycle")[:100])}
    )


routes = [
    path("v1/reports", analytics),
    path("v1/contact/<uuid:pk>/history", history),
    path("v1/account/<uuid:pk>/history", account_history),
    path("v1/opportunity/<uuid:pk>/history", deal_history),
    path("v1/case/<uuid:pk>/conversation", conversation),
    path("v1/segment/<uuid:pk>/audience", audience),
]
