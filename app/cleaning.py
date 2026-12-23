"""Load and clean orders.csv.

Rule: repair only what has one possible meaning. Anything else is kept as NULL/'unknown', which makes
the decision engine send that order to a human instead of guessing.

    python -m app.cleaning data/orders.csv reports
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from .config import TENANTS
from .text import normalize_phone

STATUSES = {"placed", "packed", "shipped", "delivered", "cancelled"}
PAYMENTS = {"cod": "COD", "card": "card", "bkash": "bKash"}


def parse_date(raw: str) -> tuple[date | None, str | None]:
    """Returns (date, note). Slash dates are DD/MM/YYYY: the export contains 13/12, 15/12, 20/12..."""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"):
        try:
            d = datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
        if fmt == "%Y-%m-%d":
            return d, None
        return d, "date_ambiguous" if fmt == "%d/%m/%Y" and d.day <= 12 else "date_format"
    return None, "date_invalid"


def clean(path: str) -> tuple[list[dict], dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        raw_rows = [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]

    # Unit prices as seen in the rest of the export; used only to describe bad amounts, never to pay.
    prices = defaultdict(Counter)
    for r in raw_rows:
        if re.fullmatch(r"\d+", r["total_bdt"]) and re.fullmatch(r"[1-9]\d*", r["qty"]):
            prices[r["tenant"], r["item"]][int(r["total_bdt"]) / int(r["qty"])] += 1

    orders, seen = {}, {}
    fixed, rejected, undecided = [], [], []

    def log(bucket, line, r, field, detail):
        bucket.append({"line": line, "tenant": r["tenant"], "order_id": r["order_id"],
                       "field": field, "detail": detail})

    for line, r in enumerate(raw_rows, start=2):
        phone = normalize_phone(r["phone"])
        key = (r["tenant"], r["order_id"])
        problem = (
            "unknown brand" if r["tenant"] not in TENANTS else
            "malformed order id" if not re.fullmatch(r"ORD-\d{4,}", r["order_id"]) else
            "phone cannot be read, so the owner is unknown" if not phone else
            "quantity is not a positive whole number" if not re.fullmatch(r"[1-9]\d*", r["qty"]) else
            "unknown payment method" if r["payment"].lower() not in PAYMENTS else None)
        if problem:
            log(rejected, line, r, "row", problem)
            continue
        if key in seen:
            if seen[key] == r:
                log(rejected, line, r, "row", "exact duplicate of an earlier row; one copy kept")
            else:
                orders[key]["issues"].append("conflicting_duplicate")
                log(undecided, line, r, "row", "same order id, different content; first kept, humans only")
            continue
        seen[key] = r

        issues, qty = [], int(r["qty"])
        if phone != r["phone"]:
            log(fixed, line, r, "phone", "rewritten as +8801XXXXXXXXX")

        order_date, note = parse_date(r["order_date"])
        if note == "date_invalid":
            issues.append(note)
            log(undecided, line, r, "order_date", f"{r['order_date']!r} is not a real date; left empty")
        elif note:
            log(fixed, line, r, "order_date",
                "read as DD/MM/YYYY (both day and month are 12 or less)" if note == "date_ambiguous"
                else "rewritten as YYYY-MM-DD")

        total = int(r["total_bdt"]) if re.fullmatch(r"-?\d+", r["total_bdt"]) else None
        usual = prices[r["tenant"], r["item"]].most_common(1)
        expected = int(usual[0][0] * qty) if usual else None
        if total is None or total <= 0 or (expected and total != expected):
            issues.append("amount_untrusted")
            log(undecided, line, r, "total_bdt",
                f"{r['total_bdt']!r} is not usable (qty x usual price would be {expected}); left empty")
            total = None

        status = r["status"].lower()
        if status not in STATUSES:
            issues.append("status_unknown")
            log(undecided, line, r, "status", f"{r['status']!r}; stored as 'unknown'")
            status = "unknown"

        orders[key] = {"tenant": r["tenant"], "order_id": r["order_id"], "phone": phone, "item": r["item"],
                       "qty": qty, "total_bdt": total, "order_date": order_date, "status": status,
                       "payment": PAYMENTS[r["payment"].lower()], "issues": issues}

    by_id = defaultdict(set)
    for tenant, oid in orders:
        by_id[oid].add(tenant)
    report = {"rows_read": len(raw_rows), "orders_loaded": len(orders),
              "order_ids_shared_by_brands": sum(len(t) > 1 for t in by_id.values()),
              "fixed": fixed, "rejected": rejected, "undecided": undecided}
    return list(orders.values()), report


def to_markdown(rep: dict) -> str:
    def table(rows):
        return "\n".join(["| Line | Brand | Order | Field | Detail |", "|---|---|---|---|---|"] + [
            f"| {x['line']} | {x['tenant']} | {x['order_id']} | {x['field']} | {x['detail']} |" for x in rows])
    counts = Counter((x["field"], x["detail"]) for x in rep["fixed"])
    return f"""# Order cleaning report

Generated by `python -m app.cleaning`. Rows read: **{rep['rows_read']}**, orders loaded: **{rep['orders_loaded']}**.

{rep['order_ids_shared_by_brands']} order ids are used by more than one brand, so an order is identified by
(brand, order id) and never by order id alone.

## Fixed (one possible meaning)

| Field | Repair | Rows |
|---|---|---|
""" + "\n".join(f"| {f} | {d} | {n} |" for (f, d), n in sorted(counts.items())) + f"""

Slash dates are read as DD/MM because the export contains days above 12 in first position and none in
second position. Every row is listed in `orders_cleaning.json`.

## Rejected ({len(rep['rejected'])})

{table(rep['rejected'])}

## Could not decide ({len(rep['undecided'])})

These orders are loaded, but the uncertain field is left empty. Customers can still look them up. Any
cancellation, address change or refund that depends on the field goes to a human.

{table(rep['undecided'])}

## Not in the export at all

- **Delivery date.** Return windows run "from delivery". The service proves a request is inside the window
  only when even the order date is; otherwise a human checks the delivery date.
- **Delivery address.** An address change is stored on the order; there is no old address to compare with.
"""


if __name__ == "__main__":
    _, result = clean(sys.argv[1])
    out = Path(sys.argv[2])
    (out / "orders_cleaning.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    (out / "orders_cleaning.md").write_text(to_markdown(result))
    print({k: v if isinstance(v, int) else len(v) for k, v in result.items()})
