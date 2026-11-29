from decimal import Decimal

from suite.validation import money

UNION_TERRITORIES = {"04", "26", "31", "35", "38", "97"}


def calculate(lines, origin, place):
    totals = {key: Decimal(0) for key in ("taxable", "cgst", "sgst", "utgst", "igst", "cess_amount", "total")}
    result = []
    for source in lines:
        gross = Decimal(source["quantity"]) * Decimal(source["price"])
        base = money(gross * (1 - Decimal(source["discount"]) / 100))
        tax = base * Decimal(source["gst"]) / 100
        values = dict.fromkeys(totals, Decimal(0))
        values["taxable"] = base
        if origin == place:
            values["cgst"] = money(tax / 2)
            values["utgst" if origin in UNION_TERRITORIES else "sgst"] = money(tax / 2)
        else:
            values["igst"] = money(tax)
        values["cess_amount"] = money(base * Decimal(source["cess"]) / 100)
        values["total"] = sum(values.values())
        for key in totals:
            totals[key] += values[key]
        result.append({**source, **{k: str(money(v)) for k, v in values.items()}})
    return result, {k: str(money(v)) for k, v in totals.items()}


def financial_year(day):
    return day.year if day.month >= 4 else day.year - 1
