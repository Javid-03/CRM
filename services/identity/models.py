import uuid

from django.contrib.auth.models import User
from django.db import models


class PlatformOwner(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name="platform_owner")

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="singleton_owner")]


class Organization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    status = models.CharField(
        max_length=12, default="Pending", choices=[(v, v) for v in ("Pending", "Active", "Suspended")]
    )
    grants = models.JSONField(default=dict, blank=True)
    ceiling = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="company_membership")
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="members")
    portal_only = models.BooleanField(default=False)


class Delegation(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="delegation")
    organizations = models.ManyToManyField(Organization, blank=True)
    modules = models.JSONField(default=list, blank=True)


class AccessEntry(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="access_entries")
    actor = models.CharField(max_length=150)
    change = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]


class SupportRequest(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="support_requests")
    subject = models.CharField(max_length=150)
    resolved = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated", "-pk"]


class SupportMessage(models.Model):
    ticket = models.ForeignKey(SupportRequest, on_delete=models.CASCADE, related_name="messages")
    author = models.CharField(max_length=150)
    administrative = models.BooleanField()
    body = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
