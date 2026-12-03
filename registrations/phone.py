"""Phone numbers are the main contact, so one number must always look the same however it's typed."""

import re

NIGERIA = "234"


def normalise_phone(raw):
    """Return the number as +<country><number>, or None if it can't be a phone number.

    Nigerian numbers may be typed locally (0803 123 4567), without the 0 (803 123 4567) or
    internationally (+234 803 123 4567, 234...). Other countries need the + and country code.
    """
    raw = (raw or "").strip()
    international = raw.startswith("+")
    digits = re.sub(r"[\s\-().]", "", raw).lstrip("+")
    if not digits.isdigit():
        return None
    if international or (digits.startswith(NIGERIA) and len(digits) == 13):
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if digits.startswith("0") and len(digits) == 11:
        return f"+{NIGERIA}{digits[1:]}"
    if len(digits) == 10 and digits[0] in "789":
        return f"+{NIGERIA}{digits}"
    return None
