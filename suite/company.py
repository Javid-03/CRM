"""Read the deployer's public company profile. Authentication secrets live in the environment."""

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email

from .validation import GSTIN, state

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "company"


@dataclass(frozen=True)
class Company:
    display_name: str
    legal_name: str
    registered_address: str
    gstin: str
    requires_irp: bool
    email: str
    phone: str
    logo_uri: str

    def invoice_brand(self):
        return {"name": self.display_name, "logo": self.logo_uri, "email": self.email, "phone": self.phone}


def logo_uri(directory, filename):
    if not filename:
        return ""
    asset = (directory / filename).resolve()
    if asset.parent != directory.resolve() or asset.stat().st_size > 256 * 1024:
        raise ValueError("Use a logo in the profile directory, up to 256 KiB.")
    data = asset.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise ValueError("Use a PNG, JPEG or WebP logo.")
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def load_company(directory):
    path = Path(directory) / "profile.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Expected a JSON object.")
        limits = {
            "display_name": 150,
            "legal_name": 150,
            "registered_address": 2000,
            "gstin": 15,
            "email": 254,
            "phone": 40,
            "logo_file": 255,
        }
        if set(raw) - (set(limits) | {"requires_irp"}):
            raise ValueError("Unknown company profile field.")
        clean = {}
        for field, length in limits.items():
            value = raw.get(field, "")
            if not isinstance(value, str) or len(value) > length:
                raise ValueError(f"Use text up to {length} characters for {field}.")
            clean[field] = value.strip()
        if not clean["display_name"] or any(c in clean["display_name"] for c in "\r\n"):
            raise ValueError("Enter a single-line display name.")
        clean["legal_name"] = clean["legal_name"] or clean["display_name"]
        if clean["gstin"]:
            GSTIN(clean["gstin"])
            state(clean["gstin"][:2])
            if not clean["registered_address"]:
                raise ValueError("Enter a registered address with the GSTIN.")
        if clean["email"]:
            validate_email(clean["email"])
        irp = raw.get("requires_irp", False)
        if not isinstance(irp, bool):
            raise ValueError("requires_irp must be true or false.")
        logo = logo_uri(path.parent, clean.pop("logo_file"))
        return Company(**clean, requires_irp=irp, logo_uri=logo)
    except (ValueError, OSError, ValidationError) as exc:
        raise ImproperlyConfigured(f"Invalid company profile at {path}: {exc}") from exc


def active_company():
    from django.conf import settings

    from .tenancy import LEGACY_ID, current

    scope = current.get()
    if scope.company_id == LEGACY_ID:
        return settings.COMPANY
    return Company(scope.name, scope.name, "", "", False, "", "", "")


def context(request):
    from django.conf import settings

    # The owner console and public entry pages use the deployment's file-based branding.
    return {
        "company": settings.COMPANY
        if request.path.startswith(("/control/", "/access/", "/login/", "/register/"))
        else active_company()
    }
