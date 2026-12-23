"""The decision engine: a pure function from (message, form, orders, policy) to a decision.

Nothing here trusts the model. Order ids are resolved against the customer's own orders, amounts come from
the order, policy comes from versioned rules, and anything the rules do not cover goes to a human.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .config import AUTO_REFUND_LIMIT_BDT, TENANTS
from .model import Understanding
from .policies import Rules
from .replies import money, render, status_word
from .text import has_bangla, latin_digits, negated, order_refs, unexplained_numbers

DHAKA = timezone(timedelta(hours=6))


@dataclass
class Context:
    tenant: str
    text: str
    sent_at: datetime
    history: list[str]                 # this customer's earlier messages, oldest first
    orders: dict[str, dict]            # only this customer's orders with this brand
    refunds: dict[str, dict]
    policy_body: str
    rules: Rules
    superseded: bool = False           # a message the customer sent later has already reached us
    degraded: bool = False             # the form came from keywords, not the model
    auto_refunded_bdt: int = 0         # sent to this customer without a human in the last 30 days


@dataclass
class Decision:
    action: str                        # what the customer asked for, or 'handover'
    status: str                        # done | answered | refused | needs_info | pending_approval | queued
    reply: str
    order_id: str | None = None
    # At most one change: ('cancel',) ('address', text) ('refund', {...})
    change: tuple | None = None
    refund: dict | None = None         # refund row to create
    handover: str | None = None        # reason, when a human must follow up
    notes: list[str] = field(default_factory=list)


def decide(u: Understanding, ctx: Context) -> Decision:
    lang = u.language

    def say(key, order=None, **kw):
        if order:
            kw = {"order_id": order["order_id"], "item": order["item"],
                  "status": status_word(order["status"], lang), **kw}
            if order["total_bdt"]:
                kw.setdefault("amount", money(order["total_bdt"], lang))
        return render(key, lang, **kw)

    def handover(reason, order=None):
        return Decision("handover", "queued", say("handover"), order and order["order_id"], handover=reason)

    def listing():
        newest = sorted(ctx.orders.values(), key=lambda o: str(o["order_date"] or ""), reverse=True)
        more = f" (+{len(newest) - 8})" if len(newest) > 8 else ""
        return ", ".join(f"{o['order_id']} ({o['item']}, {status_word(o['status'], lang)})"
                         for o in newest[:8]) + more

    if u.about_other_people:
        return Decision("none", "refused", say("privacy"))
    if u.intent == "human":
        return handover("customer asked for a person")
    if u.several_requests:
        return handover("several requests in one message")
    if u.intent in ("policy_question", "other"):
        return _answer(u, ctx, say, handover, lang)

    # --- which order? ---
    changes_something = u.intent != "order_status"
    typed = order_refs(ctx.text, ctx.orders)
    typed_before = {r for h in ctx.history for r in order_refs(h, ctx.orders)}
    order = None
    if typed:
        if len(typed) == 1:
            order = ctx.orders.get(typed[0])
        elif not changes_something and u.order_id in typed:
            order = ctx.orders.get(u.order_id)
        elif any(t in ctx.orders for t in typed):
            return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
        if order is None:
            # Same words whether the order does not exist or belongs to someone else.
            return Decision(u.intent, "refused", say("not_found"))
    elif not ctx.orders:
        return Decision(u.intent, "refused", say("no_orders"))
    elif changes_something and unexplained_numbers(ctx.text, ctx.orders, u.new_address or ""):
        # "cancel 1005" from someone who only has 1011 must never touch 1011.
        return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
    elif len(ctx.orders) == 1:
        order = next(iter(ctx.orders.values()))
    elif u.order_id in ctx.orders and (not changes_something or u.order_id in typed_before):
        order = ctx.orders[u.order_id]

    if u.intent == "order_status":
        if order is None:
            return Decision("order_status", "answered", say("status_list", orders=listing()))
        if order["status"] == "unknown":
            return Decision("order_status", "answered", say("status_unknown", order), order["order_id"],
                            handover="order status is missing from the export")
        reply = say("status_one", order)
        if ctx.rules.delivery_note and order["status"] in ("placed", "packed", "shipped"):
            reply += " " + getattr(ctx.rules.delivery_note, lang)
        return Decision("order_status", "answered", reply, order["order_id"])

    if order is None:
        return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
    if u.intent in ("cancel", "refund") and negated(ctx.text):
        return Decision(u.intent, "needs_info", say("confirm_change", order), order["order_id"],
                        notes=["message may say NOT to do this"])
    if u.intent == "refund":
        return _refund(u, ctx, order, say, handover, lang)

    # --- cancel / address change ---
    if ctx.degraded:
        return handover(f"{u.intent} requested while the model was unavailable", order)
    if ctx.superseded:
        return Decision(u.intent, "refused", say("superseded"), order["order_id"],
                        notes=["a later message from the customer was already received"])
    if u.intent == "cancel" and order["status"] == "cancelled":
        return Decision("cancel", "done", say("already_cancelled", order), order["order_id"])
    if order["status"] == "unknown" or "conflicting_duplicate" in order["issues"]:
        return handover("order data is incomplete: " + ", ".join(order["issues"]), order)
    if order["order_id"] in ctx.refunds:
        return handover("order already has a refund", order)

    rule = ctx.rules.cancel if u.intent == "cancel" else ctx.rules.address_change
    if rule is None:
        return handover(f"policy does not cover {u.intent}", order)
    if u.intent == "cancel" and rule.cod_only and order["payment"] != "COD":
        return handover("policy only covers cancelling cash-on-delivery orders", order)
    if order["status"] not in rule.allowed_statuses:
        return Decision(u.intent, "refused", say("too_late", order), order["order_id"])

    if u.intent == "address_change":
        address = (u.new_address or "").strip()
        if not _complete_address(address, ctx):
            return Decision("address_change", "needs_info", say("need_address", order), order["order_id"])
        return Decision("address_change", "done", say("address_changed", order, address=address),
                        order["order_id"], change=("address", address))

    d = Decision("cancel", "done", say("cancelled", order), order["order_id"], change=("cancel",))
    if order["payment"] != "COD":
        if order["total_bdt"] is None:
            d.handover = "cancelled prepaid order has no trusted amount to refund"
            d.reply += " " + say("handover")
        else:
            d.reply = say("cancelled_prepaid", order)
            d.refund = _row(order, "cancelled_before_shipping", ["policy does not state refund terms for this"])
    return d


def _row(order, reason, notes, auto=False, photo=False):
    return {"order_id": order["order_id"], "amount_bdt": order["total_bdt"], "reason": reason,
            "notes": notes, "photo_required": photo, "auto": auto}


def _refund(u, ctx, order, say, handover, lang) -> Decision:
    oid = order["order_id"]
    if existing := ctx.refunds.get(oid):
        return Decision("refund", existing["status"], say(f"refund_exists_{existing['status']}", order), oid,
                        handover="asks again after a rejected refund" if existing["status"] == "rejected" else None)
    if order["status"] == "unknown" or "conflicting_duplicate" in order["issues"] or order["total_bdt"] is None:
        return handover("order data is incomplete: " + ", ".join(order["issues"]), order)
    cod = order["payment"] == "COD"
    if cod and order["status"] != "delivered":
        return Decision("refund", "refused", say("refund_not_paid", order), oid)
    if u.wants_exchange_or_partial:
        return handover("exchange or partial refund requested", order)

    notes = []
    if ctx.degraded:
        notes.append("model unavailable: request read by keywords, check the customer's message")
    if ctx.superseded:
        notes.append("a later message from the customer exists: check they still want this")
    if cod:
        notes.append("paid in cash: agree with the customer how to return the money")

    def approval(reason, *extra, photo=False):
        reply = say("refund_pending", order) + (" " + say("photo") if photo else "")
        return Decision("refund", "pending_approval", reply, oid,
                        refund=_row(order, reason, notes + list(extra), photo=photo))

    if order["status"] == "cancelled":
        return approval("cancelled_order", "prepaid order is cancelled: check that payment was captured")
    if order["status"] != "delivered":
        return handover("refund requested before delivery", order)

    reason, rules = u.refund_reason, ctx.rules
    # The export has no delivery date. Delivery is never before the order date, so a request is provably
    # inside the window when even the order date is. Otherwise a human has to check.
    ordered = order["order_date"] and datetime.combine(order["order_date"], datetime.min.time(), DHAKA)
    age = ctx.sent_at - ordered if ordered else None

    def in_window(limit: timedelta) -> str | None:
        if age is not None and age < limit:
            return None
        placed = f"ordered {order['order_date']}" if ordered else "order date unknown"
        return f"check the delivery date: {placed}, window is {limit} from delivery"

    if reason in ("damaged", "expired"):
        if not rules.damaged or reason not in rules.damaged.reasons:
            return handover(f"policy does not cover a refund for: {reason}", order)
        window = rules.damaged.window_hours and in_window(timedelta(hours=rules.damaged.window_hours))
        return _finish(approval, notes, order, reason, window, rules.damaged.photo_required, say,
                       ctx.auto_refunded_bdt)
    if reason == "dead_on_arrival" and rules.returns:
        return approval(reason, "have the unit checked", in_window(timedelta(days=rules.returns.window_days))
                        or "inside the return window")
    if reason in ("not_received", "wrong_item", "other", "dead_on_arrival"):
        return handover(f"refund reason needs a person: {reason}", order)
    if reason is None:
        if ctx.degraded:
            return approval("not_stated")
        return Decision("refund", "needs_info", say("refund_reason", order), oid)

    # changed_mind
    if rules.returns is None:
        return handover("policy does not cover returns", order)
    if not rules.returns.accepted:
        return Decision("refund", "refused", say("refund_not_returnable", order), oid)
    if rules.returns.condition and not u.condition_confirmed:
        return Decision("refund", "needs_info", say("refund_condition", order,
                        condition=getattr(rules.returns.condition, lang)), oid)
    on_sale = order["order_date"] and any(
        s.item_contains.lower() in order["item"].lower() and s.ordered_from <= order["order_date"] <= s.ordered_to
        for s in rules.sale)
    days = rules.returns.window_days
    if on_sale and rules.returns.sale_window_days is not None:
        days = rules.returns.sale_window_days
        notes.append("sale item")
    # Days are counted as calendar days, so the last day counts in full.
    return _finish(approval, notes, order, reason, in_window(timedelta(days=days + 1)), False, say,
                   ctx.auto_refunded_bdt)


def _finish(approval, notes, order, reason, window_doubt, photo, say, already) -> Decision:
    if window_doubt:
        notes.append(window_doubt)
    if order["total_bdt"] > AUTO_REFUND_LIMIT_BDT:
        notes.append(f"above BDT {AUTO_REFUND_LIMIT_BDT}")
    elif already + order["total_bdt"] > AUTO_REFUND_LIMIT_BDT:
        notes.append(f"BDT {already} was already refunded automatically to this customer in 30 days")
    if notes or photo:
        return approval(reason, photo=photo)
    return Decision("refund", "queued", say("refund_auto", order), order["order_id"],
                    refund=_row(order, reason, ["all policy conditions met"], auto=True))


def _answer(u, ctx, say, handover, lang) -> Decision:
    if u.answer and (problem := answer_problem(u.answer, ctx, lang)) is None:
        return Decision(u.intent, "answered", u.answer.strip())
    if u.intent == "other" and not ctx.degraded:
        return Decision("other", "answered", say("help"))
    note = [f"model answer blocked: {problem}"] if u.answer else []
    if u.intent == "policy_question" and ctx.policy_body:
        policy = "\n".join(x for x in ctx.policy_body.splitlines() if x.startswith("- "))
        return Decision("policy_question", "answered", say("policy_text", policy=policy),
                        handover="question not answered from policy", notes=note)
    return handover("message not understood while the model was unavailable" if ctx.degraded
                    else "policy does not answer the question")


def _complete_address(address: str, ctx: Context) -> bool:
    """The customer wrote exactly this, and the model neither cut it short nor copied the whole request."""
    words = re.findall(r"[^\W_]+", address)
    if len(address) < 8 or len(words) < 3 or order_refs(address) or \
            re.search(r"\b(address|thikana|change|cancel|order)\b|ঠিকানা", address, re.I):
        return False
    pattern = re.compile(r"[\W_]+".join(map(re.escape, words)), re.I)
    for said in (ctx.text, *ctx.history):
        if hit := pattern.search(said):
            rest = said[hit.end():]
            return not re.match(r"\s*[,/-]\s*(?!please|pls|thanks?|thank|and|ar|dhonnobad|ok)\w", rest, re.I)
    return False


_CLAIMS = re.compile(
    r"\b(i|we)(?:'ve| have|'ll| will)?\s+(?:just |already |now )?(cancel|refund|chang|updat|approv|process|sen[dt])"
    r"|has been (cancel|refund|chang|updat|approv)"
    r"|(বাতিল|রিফান্ড|পরিবর্তন|অনুমোদন) (করেছি|করা হয়েছে|করে দিয়েছি)"
    r"|(cancel|refund|change|approve) (korechi|kore diyechi|kora hoyeche|hoye geche)", re.I)


def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+", latin_digits(s).replace(",", "")))


def answer_problem(answer: str, ctx: Context, lang: str) -> str | None:
    """Why a generated answer must not be sent, or None. It may only contain what the policy contains."""
    if len(answer) > 700:
        return "too long"
    if has_bangla(answer) != (lang == "bn"):
        return "wrong language"
    if extra := _numbers(answer) - _numbers(ctx.policy_body):
        return f"numbers not in the policy: {sorted(extra)}"
    if any(name.lower() in answer.lower() for t, name in TENANTS.items() if t != ctx.tenant):
        return "mentions another brand"
    if any(re.search(rx, answer, re.I) for rx in ctx.rules.never_state):
        return "states something the policy forbids"
    if re.search(r"https?://|www\.|@", answer):
        return "contains a link or address"
    if _CLAIMS.search(answer):
        return "claims an action"
    return None
