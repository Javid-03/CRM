import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

STATE_CODES = set(
    "01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 26 27 29 30 31 32 33 34 35 36 37 38 97".split()
)
GSTIN = RegexValidator(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", "Enter a 15-character GSTIN.")
HSN = RegexValidator(r"^(?:[0-9]{4}|[0-9]{6}|[0-9]{8})$", "Enter a 4, 6 or 8 digit HSN/SAC.")
CODE = RegexValidator(
    r"^[A-Za-z0-9][A-Za-z0-9._/-]*$", "Use letters, digits, dots, slashes, dashes or underscores."
)


def state(value):
    if value not in STATE_CODES:
        raise ValidationError("Enter a valid Indian state or union territory code.")


def number(value, places=2, minimum=0, maximum=999999999, name="Amount"):
    try:
        result = Decimal(str(value))
        if (
            not result.is_finite()
            or not minimum <= result <= maximum
            or result != result.quantize(Decimal(1).scaleb(-places))
        ):
            raise ValueError
        return result
    except (ValueError, InvalidOperation, TypeError):
        raise ValidationError(
            f"{name} must be between {minimum} and {maximum} with up to {places} decimal places."
        )


def money(value):
    return value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def rows(value, name):
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 100
        or not all(isinstance(x, dict) for x in value)
    ):
        raise ValidationError(f"{name} requires 1–100 rows.")


def required(row, field):
    value = row.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValidationError(f"Enter {field} for every row (up to 200 characters).")
    return value.strip()


def validate_attributes(schema, values):
    if not isinstance(values, dict):
        raise ValidationError("Attributes must be an object.")
    unknown = set(values) - {f["key"] for f in schema}
    if unknown:
        raise ValidationError("Undefined attributes: " + ", ".join(sorted(unknown)))
    for f in schema:
        key = f["key"]
        value = values.get(key)
        if value is None or value == "":
            if f.get("required"):
                raise ValidationError(f"Supply {key}.")
            continue
        kind = f["type"]
        if kind == "number":
            number(value, places=6, minimum=-999999999, name=key)
        elif kind == "boolean" and not isinstance(value, bool):
            raise ValidationError(f"{key} requires true or false.")
        elif kind == "choice" and value not in f["options"]:
            raise ValidationError(f"Select a configured value for {key}.")
        elif kind in ("date", "text") and not isinstance(value, str):
            raise ValidationError(f"{key} requires text.")
        if kind == "date":
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValidationError(f"Enter an ISO date for {key}.")


def validate_schema(schema):
    if not isinstance(schema, list) or len(schema) > 100:
        raise ValidationError("Define up to 100 fields.")
    seen = set()
    for f in schema:
        if not isinstance(f, dict) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", str(f.get("key", ""))):
            raise ValidationError("Use a lowercase field key, starting with a letter.")
        if f["key"] in seen or f.get("type") not in ("text", "number", "date", "boolean", "choice"):
            raise ValidationError("Field keys must be unique and have a supported type.")
        seen.add(f["key"])
        if not isinstance(f.get("required", False), bool):
            raise ValidationError("Required must be a boolean.")
        if f["type"] == "choice":
            opts = f.get("options")
            if not isinstance(opts, list) or not opts or not all(isinstance(v, str) and v for v in opts):
                raise ValidationError("Choice fields require text options.")
