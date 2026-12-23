"""Deterministic text helpers: phones, digits, order references, script detection."""
import re

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_ORDER = re.compile(r"(?<![a-z])ord(?:er)?(?:\s*(?:no|number|id))?[\s\-_#:.]*(\d{4,})(?!\d)", re.I)
_BARE = re.compile(r"(?<![\d+])(\d{4})(?!\d)")
_MONEY = re.compile(r"(?:bdt|tk\.?|৳)\s*[\d,]+|[\d,]+\s*(?:/-|bdt|tk\b|taka|টাকা)", re.I)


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


def unexplained_numbers(text: str, own_ids=(), ignore: str = "") -> list[str]:
    """Order-like numbers that match none of the customer's orders ("cancel 1005"). Money and `ignore`
    (a new address) are skipped. Before changing anything, code must ask what such a number means."""
    t = _MONEY.sub(" ", latin_digits(text).replace(latin_digits(ignore), " ") if ignore else latin_digits(text))
    return [n for n in _BARE.findall(t) if f"ORD-{n}" not in own_ids]


_NEGATED = re.compile(
    r"\b(?:don'?t|dont|do not|not to|never|no need to|stop)\b[^.!?,]{0,25}\b(?:cancel|refund|return)"
    r"|(?:cancel|batil|refund|ferot|return)\b[^.!?,]{0,25}\b(?:na|noy)\b"
    r"|(?:বাতিল|ফেরত|রিফান্ড|ক্যানসেল)[^।!?,]{0,25}(?:না|নয়)(?![\u0980-\u09FF])", re.I)


def negated(text: str) -> bool:
    """The message seems to say NOT to cancel or refund. Used only to ask, never to act."""
    return bool(_NEGATED.search(text.replace("\u2019", "'")))


_POLITE = set("""please pls plz thanks thank you thx ok okay fast quick quickly urgent asap hi hello sir madam vai bhai apu
    taratari koren korun den din dhonnobad joldi ektu 🙏 👍 দয়া করে প্লিজ ধন্যবাদ তাড়াতাড়ি জলদি একটু করুন করেন দিন আচ্ছা ভাই আপু""".split())


def only_polite(text: str) -> bool:
    """Nothing but "please", "thank you" and the like, so it cannot take back an earlier request.
    Any unknown word makes this false, and the earlier request then waits for the customer."""
    return all(word in _POLITE for word in re.findall(r"[^\s.,!?।]+", text.lower()))


def has_bangla(text: str) -> bool:
    return bool(re.search(r"[\u0980-\u09FF]", text))

