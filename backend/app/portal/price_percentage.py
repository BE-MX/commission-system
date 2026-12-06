"""A percentage sets a fixed price. Its saved basis makes an explicit recalculation repeatable."""
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

from app.portal.pricing import MAX_PRICE


def amount_text(value):
    return format(value, ".4f") if value is not None else None


def percentage_price(basis, percent, *, standard=None, original_standard=None):
    raw = Fraction(basis) * (1 + Fraction(percent) / 100)
    if standard is not None:
        raw *= Fraction(standard) / Fraction(original_standard)
    factor = 100 if raw >= 10 else 1000
    units = int(raw * factor + Fraction(1, 2)) if raw > 0 else 0
    result = Decimal(units) / factor
    return result if 0 < result <= MAX_PRICE else None


def recalculate_percentage(snapshot, standard):
    if not snapshot or standard is None:
        return None
    return percentage_price(Decimal(snapshot["basis"]), Decimal(snapshot["percent"]),
                            standard=standard, original_standard=Decimal(snapshot["standard"]))


def markup_percent(quote, standard):
    if quote is None or standard is None:
        return None
    return ((quote / standard - 1) * 100).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
