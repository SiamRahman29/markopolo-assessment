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



# What a return policy can ask for, and how customers say it. A refund without a person needs these words from the
# customer; the model's opinion is not enough. Anything unclear goes to a person, so a missing phrase costs a click.
_STATED = {
    "unworn": re.compile(
        r"\bunworn\b|\bunused\b|\b(?:never|not|haven'?t|didn'?t|have not|did not)(?: been)? (?:worn|wore|wear|used?)\b"
        r"|\b(?:pori|use kori|babohar kori)\s*n(?:i|ai|ei)\b|\b(?:pora|use(?: kora)?) hoy\s*n(?:i|ai)\b"
        r"|অব্যবহৃত|(?:পরি|ব্যবহার করি|ব্যবহার করা হয়|পরা হয়)\s*(?:নি|নাই)(?![\u0980-\u09FF])", re.I),
    "tags": re.compile(
        r"\b(?:with|has|have) (?:(?:all|its|the|their|original|both) )*tags?\b(?: (?:still )?on\b)?"
        r"|\btags? (?:(?:is|are|still|all) )*(?:on|attached|intact|there|ache|achhe|shoho|soho|lagano)\b"
        r"|ট্যাগ\s*(?:সহ|আছে|লাগানো)", re.I),
    "sealed": re.compile(
        r"\bsealed\b|\bunopened\b|\b(?:never|not|haven'?t|didn'?t|have not|did not)(?: been)? open(?:ed)?\b"
        r"|\bseal (?:kora|ache|achhe)\b|\bkhuli\s*n(?:i|ai|ei)\b|\bkhola hoy\s*n(?:i|ai)\b"
        r"|সিল\s*(?:করা|আছে)|(?:খুলি|খোলা হয়)\s*(?:নি|নাই)(?![\u0980-\u09FF])", re.I)}
_CONDITION_WORDS = {"unworn": "unworn", "unused": "unworn", "tag": "tags", "tags": "tags", "sealed": "sealed"}
_FILLER = set("and still has have its it is in with the all a on box".split())
# "not unworn", "tags are missing": checked before the phrases above are taken out ...
_DENIED = re.compile(
    r"(?:\bnot|n't|\bno longer|\bno|\bwithout)\b[^.!?,।]{0,15}\b(?:unworn|unused|tags?|sealed)\b"
    r"|\b(?:unworn|unused|tags?|seal(?:ed)?)\b[^.!?,।]{0,20}(?:\b(?:not|nai|nei|na|noy|chhara|chara|off|gone|missing|lost)\b|n't\b)"
    r"|(?:ট্যাগ|সিল|অব্যবহৃত)[^.!?,।]{0,20}(?:নেই|নাই|নয়|ছাড়া|না(?![\u0980-\u09FF]))", re.I)
# ... and these after it, so that "never worn" is not read as "worn".
_SPOILED = re.compile(
    r"\b(?:wore|worn|wear\w*|used?|using|wash\w*|cut\w*|remov\w*|tore|torn|took|missing|lost|open\w*|broke\w*|unsealed|if|jodi"
    r"|por(?:e|echi|echhi|esi|si|echilam|lam)|use kor\w*|babohar kor\w*|kete\w*|kata|khul\w*|khola|dhu\w*|dho[wy]a)\b"
    r"|পরে(?:ছি|ছিলাম)|পরলাম|ব্যবহার কর|ধুয়ে|ধোয়া|কেটে|কাটা|ছিঁড়ে|খুলে|খোলা|যদি", re.I)


def condition_stated(condition: str, said: list[str]) -> bool:
    """The customer's own words say that the item meets the return condition, and nothing they wrote speaks against it.
    `condition` is the policy's English wording. If it asks for something we cannot check here, the answer is no."""
    words = set(re.findall(r"[a-z]+", condition.lower())) - _FILLER
    if not words or not words <= _CONDITION_WORDS.keys():
        return False
    texts = [t.replace("\u2019", "'") for t in said]
    if any(_DENIED.search(t) for t in texts):
        return False
    rest = texts
    for phrase in _STATED.values():
        rest = [phrase.sub(" ", t) for t in rest]
    if any(_SPOILED.search(t) for t in rest):
        return False
    statements = " ".join(re.sub(r"[^.!?।\n]*\?", " ", t) for t in texts)      # "must it be unworn?" states nothing
    return all(_STATED[_CONDITION_WORDS[w]].search(statements) for w in words)


_YES = set("yes yeah yep yup confirm confirmed correct sure ha haa hae hya ji jee jii hyan হ্যাঁ হ্যা হা জি জ্বি জী".split())


def plain_yes(text: str) -> bool:
    """"Yes, thanks" and nothing more. It means something only as the answer to a question we just asked."""
    words = re.findall(r"[^\s.,!।]+", text.lower())
    return any(w in _YES for w in words) and all(w in _YES or w in _POLITE for w in words)
