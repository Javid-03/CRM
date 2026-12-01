from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from suite.models import Record
from suite.validation import GSTIN, state


class Account(Record):
    name = models.CharField(max_length=150)
    billing_address = models.TextField()
    state_code = models.CharField(max_length=2, validators=[state])
    gstin = models.CharField("GSTIN", max_length=15, blank=True, validators=[GSTIN])

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "name"], name="crm_account_key")]

    def clean(self):
        if self.gstin and self.gstin[:2] != self.state_code:
            raise ValidationError("GSTIN state must match the billing state.")

    def __str__(self):
        return self.name


class Contact(Record):
    account = models.ForeignKey(Account, on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=25, blank=True)
    lifecycle = models.CharField(
        max_length=12, choices=[(s, s) for s in ("Prospect", "Customer")], default="Prospect", blank=True
    )
    interests = models.CharField("Interests / preferences", max_length=250, blank=True)
    preferred_channel = models.CharField(
        max_length=12, choices=[(s, s) for s in ("Email", "Phone", "Chat")], blank=True
    )
    email_opt_in = models.BooleanField("Consented to marketing email", default=False)
    portal_user_id = models.PositiveBigIntegerField(
        "Gateway customer user ID",
        null=True,
        blank=True,
        help_text="Link the numeric ID of the customer's gateway login to enable self-service.",
    )

    class Meta(Record.Meta):
        constraints = [
            models.UniqueConstraint(fields=["company_id", "portal_user_id"], name="crm_contact_key")
        ]

    def __str__(self):
        return self.name


class Opportunity(Record):
    name = models.CharField("Deal name", max_length=150)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, null=True, blank=True)
    owner = models.CharField(max_length=120)
    value = models.DecimalField(
        "Expected value (INR)", max_digits=14, decimal_places=2, validators=[MinValueValidator(0)]
    )
    stage = models.CharField(max_length=16, default="Lead", editable=False)
    target = models.DateField("Target close date")

    def clean(self):
        check_account(self, "contact")

    def __str__(self):
        return self.name


class Activity(Record):
    account = models.ForeignKey(Account, on_delete=models.PROTECT, null=True, blank=True)
    subject = models.CharField(max_length=150)
    kind = models.CharField(
        max_length=12, choices=[(v, v) for v in ["Call", "Chat", "Meeting", "Email", "Task"]]
    )
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, null=True, blank=True)
    opportunity = models.ForeignKey(Opportunity, on_delete=models.PROTECT, null=True, blank=True)
    owner = models.CharField(max_length=120)
    due = models.DateField()
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, default="Open", editable=False)

    def clean(self):
        if not self.account_id and not self.contact_id:
            raise ValidationError("Choose an account or a prospect for this interaction.")
        check_account(self, "contact", "opportunity")

    def __str__(self):
        return self.subject


class Case(Record):
    subject = models.CharField(max_length=150)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, null=True, blank=True)
    owner = models.CharField(max_length=120)
    priority = models.CharField(max_length=12, choices=[(v, v) for v in ("Low", "Normal", "High", "Urgent")])
    description = models.TextField()
    status = models.CharField(max_length=12, default="Open", editable=False)
    resolution = models.TextField(blank=True, editable=False)
    rating = models.PositiveSmallIntegerField(null=True, editable=False)
    feedback = models.TextField(blank=True, editable=False)

    def clean(self):
        check_account(self, "contact")

    def __str__(self):
        return self.subject


class Order(Record):
    reference = models.CharField("Order reference", max_length=40)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    opportunity = models.ForeignKey(Opportunity, null=True, blank=True, on_delete=models.PROTECT)
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, null=True, blank=True)
    campaign = models.ForeignKey(
        "Campaign", verbose_name="Attributed campaign", on_delete=models.PROTECT, null=True, blank=True
    )
    confirmed_at = models.DateTimeField(editable=False, null=True, db_index=True)
    net_value = models.DecimalField(
        "Net order value (INR)", max_digits=22, decimal_places=2, default=0, editable=False
    )
    delivery_address = models.TextField()
    lines = models.JSONField()
    status = models.CharField(max_length=16, default="Quotation", editable=False)
    buyer = models.JSONField(default=dict, editable=False)
    dispatch = models.JSONField(default=list, editable=False)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "reference"], name="crm_order_key")]

    def clean(self):
        check_account(self, "contact", "opportunity")
        if self.campaign_id and (self.campaign.mode != "Email" or self.campaign.status == "Draft"):
            raise ValidationError("Choose a launched email campaign for revenue attribution.")

    def __str__(self):
        return self.reference


def check_account(obj, *relations):
    for name in relations:
        if getattr(obj, name + "_id") and getattr(obj, name).account_id != obj.account_id:
            raise ValidationError(f"Choose a {name} for the selected account.")


class CaseMessage(Record):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="messages")
    sender = models.CharField(max_length=16, editable=False)
    channel = models.CharField(max_length=10, choices=[(s, s) for s in ("Portal", "Call", "Chat", "Email")])
    body = models.TextField(max_length=4000)

    def __str__(self):
        return self.case.subject


class Segment(Record):
    name = models.CharField(max_length=120)
    lifecycle = models.CharField(
        max_length=12, choices=Contact._meta.get_field("lifecycle").choices, blank=True
    )
    interest = models.CharField("Interest contains", max_length=100, blank=True)
    state_code = models.CharField(max_length=2, validators=[state], blank=True)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "name"], name="crm_segment_key")]

    def audience(self):
        contacts = Contact.objects.filter(email_opt_in=True)
        if self.lifecycle:
            contacts = contacts.filter(lifecycle=self.lifecycle)
        if self.interest:
            contacts = contacts.filter(interests__icontains=self.interest)
        if self.state_code:
            contacts = contacts.filter(account__state_code=self.state_code)
        return contacts

    def __str__(self):
        return self.name


class Campaign(Record):
    name = models.CharField(max_length=150)
    segment = models.ForeignKey(Segment, on_delete=models.PROTECT)
    mode = models.CharField(
        max_length=10, choices=[("Preview", "Preview"), ("Email", "Send email")], default="Preview"
    )
    cost = models.DecimalField(
        "Campaign cost (INR)", max_digits=14, decimal_places=2, validators=[MinValueValidator(0)]
    )
    steps = models.JSONField("Nurture sequence")
    status = models.CharField(max_length=12, default="Draft", editable=False)

    class Meta(Record.Meta):
        constraints = [models.UniqueConstraint(fields=["company_id", "name"], name="crm_campaign_key")]

    def __str__(self):
        return self.name


class Delivery(Record):
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT)
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT)
    address = models.EmailField()
    step = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(100)])
    due = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=12, default="Queued", db_index=True)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    note = models.CharField(max_length=200, blank=True)

    class Meta(Record.Meta):
        constraints = [
            models.UniqueConstraint(fields=["campaign", "address", "step"], name="crm_campaign_email_step")
        ]

    def __str__(self):
        return f"{self.campaign} · {self.address} · {self.step}"
