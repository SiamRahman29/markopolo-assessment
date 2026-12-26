"""Property tests: whatever the model returns and whatever the data looks like, these must hold."""
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from app.engine import DHAKA, Context, decide
from app.model import Understanding
from app.policies import PolicyIn
from app.text import negated, normalize_phone, order_refs

POLICIES = [PolicyIn.model_validate_json(p.read_text()) for p in sorted(Path("seed/policies").glob("*.json"))]
IDS = ["ORD-1001", "ORD-1002", "ORD-2001", "ORD-9999"]
STATUSES = ["placed", "packed", "shipped", "delivered", "cancelled", "refunded", "unknown"]
REFUND_STATUSES = ["pending_approval", "approved", "succeeded", "rejected", "needs_attention"]
TEXTS = st.one_of(st.text(max_size=80), st.lists(st.sampled_from(
    [*IDS, "1001", "9999", "২০০১", "cancel", "refund", "don't", "na", "taka", "House 12, Road 5, Dhaka", "বাতিল", "ORD-9999er"]),
    max_size=6).map(" ".join))


def fields(cls):
    return {n: f.annotation for n, f in cls.model_fields.items()}


FORMS = st.builds(Understanding, **{n: st.from_type(t) for n, t in fields(Understanding).items()
                                    if n not in ("order_id", "new_address")},
                  order_id=st.none() | st.sampled_from(IDS) | st.text(max_size=12),
                  new_address=st.none() | TEXTS)
ORDER = st.fixed_dictionaries({
    "item": st.sampled_from(["Jamdani saree", "Power bank", "Honey 500g"]), "qty": st.integers(1, 3),
    "total_bdt": st.none() | st.sampled_from([1, 1999, 2000, 2001, 73500]), "status": st.sampled_from(STATUSES),
    "order_date": st.none() | st.dates(date(2026, 11, 1), date(2026, 12, 25)),
    "payment": st.sampled_from(["COD", "card", "bKash"]),
    "issues": st.lists(st.sampled_from(["conflicting_duplicate", "status_unknown"]), max_size=1)})


@settings(max_examples=1000, deadline=None)
@given(u=FORMS, text=TEXTS, history=st.lists(TEXTS, max_size=2), policy=st.sampled_from(POLICIES),
       orders=st.dictionaries(st.sampled_from(IDS[:3]), ORDER, max_size=3), superseded=st.booleans(),
       degraded=st.booleans(), already=st.sampled_from([0, 1, 2000]), hours=st.integers(0, 24 * 60),
       refunds=st.dictionaries(st.sampled_from(IDS[:3]), st.sampled_from(REFUND_STATUSES), max_size=3))
def test_decisions_are_always_safe(u, text, history, policy, orders, superseded, degraded, already, hours, refunds):
    check(u, text, history, policy, {k: {**v, "order_id": k} for k, v in orders.items()}, superseded, degraded, already, hours,
          {k: {"status": v} for k, v in refunds.items() if k in orders and orders[k]["total_bdt"]})     # a refund always has an amount


# Random forms rarely get as far as moving money or changing an order. These start one step before it.
@settings(max_examples=1000, deadline=None)
@given(intent=st.sampled_from(["cancel", "address_change", "refund"]), policy=st.sampled_from(POLICIES),
       total=st.sampled_from([1, 1999, 2000, 2001]), already=st.sampled_from([0, 1, 1999, 2000]),
       status=st.sampled_from(["placed", "delivered"]), payment=st.sampled_from(["card", "COD"]), age=st.integers(-3, 15),
       superseded=st.booleans(), degraded=st.booleans(), confirmed=st.booleans(),
       said=st.sampled_from(["", ", unworn with tags on, in its sealed box", ", unworn with tags on, sealed box, but I used it"]))
def test_the_last_step_before_acting(intent, policy, total, already, status, payment, age, superseded, degraded, confirmed, said):
    address = "House 12, Road 5, Dhaka"
    u = Understanding(language="en", intent=intent, order_id="ORD-1001", new_address=address, refund_reason="changed_mind",
                      condition_confirmed=confirmed)
    order = {"order_id": "ORD-1001", "item": "Power bank", "qty": 1, "total_bdt": total, "status": status,
             "payment": payment, "issues": [], "order_date": date(2026, 12, 25 - age)}
    d = check(u, f"{intent} ORD-1001 to {address}{said}", [], policy, {"ORD-1001": order}, superseded, degraded, already,
              (54 * 24) + 12)                                   # 25 December, noon
    window = policy.rules.returns.window_days
    if d.refund and d.refund["auto"]:
        assert confirmed and 0 <= age <= window             # below 0: sent before the order was placed
        assert not policy.rules.returns.condition or (said and "used" not in said)      # the customer said so


def check(u, text, history, policy, orders, superseded, degraded, already, hours, refunds=None):
    refunds = refunds or {}
    sent = datetime(2026, 11, 1, tzinfo=DHAKA) + timedelta(hours=hours)
    d = decide(u, Context(policy.tenant, text, sent, history, orders, refunds, policy.body, policy.rules,
                          superseded, degraded, auto_refunded_bdt=already))
    r = policy.rules
    assert d.reply
    typed = order_refs(text, orders)
    assert all(refunds[x]["status"] == "pending_approval" for x in d.withdraws)
    if u.intent == "withdraw":
        assert not d.change and not d.refund                 # taking something back never starts anything
        pending = {k for k, r in refunds.items() if r["status"] == "pending_approval"}
        if pending and not typed and not d.order_id and not u.about_other_people:
            assert set(d.withdraws) == pending                # unclear which one: every approver sees it
    if "Nothing has been changed" in d.reply:                 # never said while money is moving
        assert not any(r["status"] in ("approved", "succeeded", "needs_attention") for r in refunds.values())
    if d.refund:
        assert d.order_id not in refunds
    if d.change or d.refund:
        o = orders[d.order_id]                               # only ever one of the customer's own orders
        assert not typed or typed == [d.order_id]             # and never a different one than they named
        if typed and not degraded:                            # "keep ORD-1, cancel the other": the model must agree
            assert d.order_id in order_refs(u.order_id or "", orders)
        assert o["status"] != "unknown" and "conflicting_duplicate" not in o["issues"]
    if d.change:
        assert not degraded and not superseded
        rule = r.cancel if d.change[0] == "cancel" else r.address_change
        assert rule and o["status"] in rule.allowed_statuses
    if d.change and d.change[0] == "cancel":
        assert not negated(text)
    if d.change and d.change[0] == "address":
        words = re.findall(r"[^\W_]+", d.change[1].lower())
        assert any(words == re.findall(r"[^\W_]+", said.lower())[i:i + len(words)]       # the customer's own words
                   for said in (text, *history) for i in range(len(said)))
    if d.refund:
        assert d.refund["amount_bdt"] == o["total_bdt"] > 0
        if d.refund["auto"]:
            assert o["total_bdt"] + already <= 2000 and o["status"] == "delivered" and o["payment"] != "COD"
            assert not degraded and not superseded and not d.refund["photo_required"]
            assert o["order_date"] is not None and o["order_date"] <= sent.date()
        else:
            assert d.status == "pending_approval" or d.action == "cancel"
    if d.status == "queued" and not (d.refund and d.refund["auto"]):
        assert d.handover                                     # "a person will contact you" is always true

    return d


@given(st.text(max_size=300))
def test_text_helpers_never_fail(s):
    order_refs(s, {"ORD-1001"})
    negated(s)
    normalize_phone(s)
