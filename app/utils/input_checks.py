"""Checks on values sent by the client. The browser's own checks can be skipped, so every
value is checked again here before it reaches the database."""

import math

DESCRIPTION_CHARS = 200   # the column sizes in models.Transaction
CATEGORY_CHARS = 50


def number(value):
    """A real number, or ValueError. NaN must be refused explicitly: every comparison with it
    is false, so it gets past checks such as "amount <= 0" and ruins the stored balance."""
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("must be a valid number") from None
    if not math.isfinite(result):
        raise ValueError("must be a valid number")
    return result


def transaction_text_error(data):
    """A message for the user if the description or category cannot be stored, else None."""
    for field, limit in (("description", DESCRIPTION_CHARS), ("category", CATEGORY_CHARS)):
        value = data.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            return f"{field.capitalize()} must be text"
        if len(value) > limit:
            return f"{field.capitalize()} must be at most {limit} characters (it has {len(value)})"
    return None
