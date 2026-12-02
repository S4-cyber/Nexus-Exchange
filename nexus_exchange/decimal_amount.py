"""Bounded fixed-point rendering for source-asserted opportunity amounts."""
from decimal import Decimal


def amount_text(amount):
    """Validate before rendering, without rounding or coercing model fields."""
    if type(amount) is not Decimal or not amount.is_finite():
        raise ValueError("finite Decimal amount required")
    if (amount.is_signed() or amount.adjusted() >= 12 and not amount.is_zero()
            or amount.as_tuple().exponent < -4):
        raise ValueError("amount outside supported precision")
    return format(amount, "f")
