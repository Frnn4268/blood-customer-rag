"""Hides personal data that no answer needs, before a question leaves for Claude."""

import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# 7 digits or more, with the usual separators.
_NUMBER = re.compile(r"(?<![\w-])\+?\d(?:[ ().-]{0,2}\d){6,18}(?![\w-])")


# Two order numbers in a row, or a date like 2010-12-01, are not personal and the answer may need them.
_HARMLESS = re.compile(r"\d{5,6}( \d{5,6})+|\d{4}-\d{2}-\d{2}")


def mask(text: str) -> str:
    """Email addresses, phone numbers and card numbers. Names are kept, because no pattern finds them reliably."""
    return _NUMBER.sub(lambda n: n[0] if _HARMLESS.fullmatch(n[0]) else "[number]", _EMAIL.sub("[email]", text))
