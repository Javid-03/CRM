"""Allowed private HTTP callers and operations."""

DOMAINS = ("crm", "inventory", "mes", "billing")
LINKS = {
    **{("gateway", domain): {"v1"} for domain in DOMAINS},
    ("gateway", "crm"): {"v1", "customer-portal", "unsubscribe"},
    ("crm", "inventory"): {"product", "shipment", "validate-stock"},
    ("mes", "inventory"): {"product", "production", "validate-stock", "validate-locations"},
    ("mes", "crm"): {"order"},
    ("billing", "crm"): {"order"},
}


def key_name(sender, receiver):
    return f"TOKEN_{sender}_{receiver}".upper()
