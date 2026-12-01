from datetime import timedelta
from email.utils import formataddr, parseaddr
from smtplib import SMTPException
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from suite.company import active_company
from suite.tenancy import LEGACY_ID, Scope, current, in_company
from suite.validation import number, required, rows

from .models import Campaign, Contact, Delivery


def sequence(campaign):
    rows(campaign.steps, "Nurture sequence")
    steps = []
    for row in campaign.steps:
        delay = number(row.get("delay_days") or 0, places=0, maximum=365, name="Delay in days")
        subject = required(row, "subject")
        body = row.get("body")
        if (
            "\n" in subject
            or "\r" in subject
            or not isinstance(body, str)
            or not 1 <= len(body.strip()) <= 10000
        ):
            raise ValidationError(
                "Each step needs a single-line subject and a message of up to 10,000 characters."
            )
        steps.append({"delay_days": int(delay), "subject": subject, "body": body.strip()})
    campaign.steps = steps


def delivery(campaign, contact, address, step, now):
    item = campaign.steps[step - 1]
    return Delivery(
        campaign=campaign,
        contact=contact,
        address=address,
        step=step,
        due=now + timedelta(days=item["delay_days"]),
        subject=item["subject"],
        body=item["body"].replace("{name}", contact.name),
    )


def launch(campaign, data):
    if campaign.mode == "Email" and not (
        settings.EMAIL_HOST and settings.DEFAULT_FROM_EMAIL and settings.MARKETING_ORIGIN
    ):
        raise ValidationError(
            "Configure the sending address, SMTP host and public unsubscribe origin before launching email."
        )
    now = timezone.now()
    seen = set()
    batch = []
    for person in campaign.segment.audience().order_by("pk").iterator():
        address = person.email.strip().lower()
        if address in seen:
            continue
        seen.add(address)
        batch.append(delivery(campaign, person, address, 1, now))
        if len(batch) == 500:
            Delivery.objects.bulk_create(batch)
            batch.clear()
    if not seen:
        raise ValidationError("The segment has no opted-in recipients.")
    Delivery.objects.bulk_create(batch)
    campaign.status = "Running"
    campaign.save()


def advance(job):
    if job.step < len(job.campaign.steps):
        delivery(job.campaign, job.contact, job.address, job.step + 1, timezone.now()).save()


def finish_campaign(campaign):
    campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
    if not campaign.delivery_set.filter(status__in=["Queued", "Sending", "Review"]).exists():
        campaign.status = "Completed"
        campaign.save()


def reconcile(job, data):
    # The operator checks provider logs before choosing whether another send is safe.
    outcome = data.get("outcome")
    if outcome not in ("Accepted", "Retry", "Skip"):
        raise ValidationError("Choose Accepted, Retry or Skip.")
    job.status = {"Accepted": "Sent", "Retry": "Queued", "Skip": "Skipped"}[outcome]
    job.note = "Reconciled by operator"
    job.save()
    if outcome == "Accepted":
        advance(job)
    finish_campaign(job.campaign)


def unsubscribe(token):
    try:
        values = signing.loads(token, salt="crm.unsubscribe")
        if len(values) == 2:
            _, address = values
            tenant = LEGACY_ID
        else:
            tenant_id, _, address = values
            tenant = UUID(tenant_id)
    except (ValueError, TypeError, signing.BadSignature):
        raise ValidationError("This preference link is invalid.")
    with in_company(Scope(tenant)):
        Contact.objects.filter(email__iexact=address).update(email_opt_in=False, updated=timezone.now())


def process_one():
    now = timezone.now()
    # SMTP acceptance can be ambiguous after a process or network failure.
    Delivery.objects.filter(status="Sending", updated__lt=now - timedelta(minutes=10)).update(
        status="Review", note="Delivery interrupted. Check the mail provider before retrying.", updated=now
    )
    with transaction.atomic():
        job = (
            Delivery.objects.select_for_update()
            .filter(status="Queued", due__lte=now, campaign__status="Running")
            .order_by("due", "pk")
            .first()
        )
        if not job:
            return False
        person = job.contact
        if not person.email_opt_in or person.email.strip().lower() != job.address:
            job.status = "Skipped"
            job.note = "Consent withdrawn or address changed"
        elif job.campaign.mode == "Preview":
            job.status = "Previewed"
            advance(job)
        else:
            job.status = "Sending"
        job.save()
        if job.status != "Sending":
            finish_campaign(job.campaign)
            return True
    token = signing.dumps(
        [str(current.get().company_id), str(person.pk), job.address], salt="crm.unsubscribe"
    )
    address = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
    body = f"{job.body}\n\n{active_company().display_name}\nUnsubscribe: {settings.MARKETING_ORIGIN}/unsubscribe/{token}/"
    try:
        message = EmailMessage(
            job.subject,
            body,
            formataddr((active_company().display_name, address)),
            [job.address],
            headers={"Message-ID": f"<{job.pk}@{address.rpartition('@')[2]}>"},
        )
        accepted = message.send() == 1
    except (OSError, SMTPException, ValueError):
        accepted = False
    with transaction.atomic():
        job = Delivery.objects.select_for_update().get(pk=job.pk)
        job.status = "Sent" if accepted else "Review"
        job.note = "" if accepted else "Confirm acceptance with your mail provider."
        job.save()
        if accepted:
            advance(job)
        finish_campaign(job.campaign)
    return True
