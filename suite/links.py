"""Allowed private HTTP callers and operations."""

DOMAINS = ("crm", "inventory", "mes", "billing")
LINKS = {
    **{("gateway", domain): {"v1", "company-backup", "company-report"} for domain in DOMAINS},
    ("gateway", "crm"): {"v1", "customer-portal", "unsubscribe", "company-backup", "company-report"},
    ("crm", "inventory"): {"product", "shipment", "validate-stock"},
    ("mes", "inventory"): {"product", "production", "validate-stock", "validate-locations"},
    ("mes", "crm"): {"order"},
    ("billing", "crm"): {"order"},
    ("crm", "gateway"): {"campaign-policy"},
}


def key_name(sender, receiver):
    return f"TOKEN_{sender}_{receiver}".upper()
