from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from suite.validation import number

from .models import Case, CaseMessage, Contact


def content(data, name, limit=4000):
    value = data.get(name)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValidationError(f"Enter {name} (up to {limit} characters).")
    return value.strip()


def staff_reply(case, data):
    channel = data.get("channel")
    if channel not in ("Portal", "Call", "Chat", "Email"):
        raise ValidationError("Select a support channel.")
    CaseMessage.objects.create(case=case, channel=channel, sender="Support", body=content(data, "body"))


def portal(data):
    person = get_object_or_404(Contact, portal_user_id=data["user_id"], account__isnull=False)
    cases = Case.objects.filter(contact=person, account_id=person.account_id)
    action = data.get("action", "list")
    if action == "list":
        return {
            "contact": person.name,
            "items": list(cases.values("id", "subject", "priority", "status", "updated")),
        }
    with transaction.atomic():
        if action == "create":
            case = Case.objects.create(
                contact=person,
                account=person.account,
                owner="Support",
                priority="Normal",
                subject=content(data, "subject", 150),
                description=content(data, "description"),
            )
        else:
            case = get_object_or_404(cases.select_for_update(), pk=data.get("case"))
            if action == "message" and case.status != "Resolved":
                CaseMessage.objects.create(
                    case=case, channel="Portal", sender="Customer", body=content(data, "body")
                )
                case.save(update_fields=["updated"])
            elif action == "feedback" and case.status == "Resolved":
                case.rating = int(number(data.get("rating"), 0, 1, 5, "Rating"))
                case.feedback = content(data, "feedback") if data.get("feedback") else ""
                case.save()
            elif action != "detail":
                raise ValidationError("This action is unavailable for the current ticket.")
        return {
            "id": case.pk,
            "subject": case.subject,
            "description": case.description,
            "status": case.status,
            "resolution": case.resolution,
            "rating": case.rating,
            "feedback": case.feedback,
            "messages": list(
                case.messages.order_by("created").values("sender", "channel", "body", "created")
            ),
        }
