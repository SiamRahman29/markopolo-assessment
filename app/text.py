"""Deterministic text helpers: phones, digits, order references, script detection."""
import re

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_ORDER = re.compile(r"\bord(?:er)?[\s\-_#:]*(\d{4,})\b", re.I)
_BARE = re.compile(r"(?<![\d+])(\d{4})(?!\d)")


def latin_digits(s: str) -> str:
    return s.translate(_BN_DIGITS)


def normalize_phone(raw: str) -> str | None:
    """Any Bangladeshi mobile spelling -> +8801XXXXXXXXX, or None."""
    digits = re.sub(r"\D", "", latin_digits(raw))
    digits = digits.removeprefix("88")
    return f"+88{digits}" if re.fullmatch(r"01[3-9]\d{8}", digits) else None


def order_refs(text: str, own_ids=()) -> list[str]:
    """Order ids the customer typed. A bare number counts only when it is one of their own orders,
    so a house number is never mistaken for an order."""
    t = latin_digits(text)
    found = [f"ORD-{n}" for n in _ORDER.findall(t)]
    found += [f"ORD-{n}" for n in _BARE.findall(t) if f"ORD-{n}" in own_ids]
    return list(dict.fromkeys(found))


def has_bangla(text: str) -> bool:
    return bool(re.search(r"[\u0980-\u09FF]", text))


def squash(text: str) -> str:
    return re.sub(r"[\W_]+", " ", latin_digits(text).lower()).strip()
