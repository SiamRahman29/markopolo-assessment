"""The decision engine: a pure function from (message, form, orders, policy) to a decision.

Nothing here trusts the model. Order ids are resolved against the customer's own orders, amounts come from
the order, policy comes from versioned rules, and anything the rules do not cover goes to a human.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .config import AUTO_REFUND_LIMIT_BDT
from .model import Understanding
from .policies import Rules
from .replies import LANGS, money, render, status_word
from .text import condition_stated, negated, order_refs, plain_yes, unexplained_numbers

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
    superseded: bool = False           # a later message that may change this request has already reached us
    degraded: bool = False             # the form came from keywords, not a model
    last_reply: str = ""               # what we answered to the message just before this one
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
    withdraws: list[str] = field(default_factory=list)     # pending refunds whose approver must see this message


def decide(u: Understanding, ctx: Context) -> Decision:
    d = _decide(u, ctx)
    # Whatever the reply is, a message that may take a refund back must reach the person who approves it.
    # The customer's words are enough, so this also works when the model is wrong or down.
    if not u.about_other_people and (u.intent == "withdraw" or (
            u.intent not in ("order_status", "policy_question") and negated(ctx.text))):
        pending = [oid for oid, r in ctx.refunds.items() if r["status"] == "pending_approval"]
        named = order_refs(ctx.text, ctx.orders) or ([d.order_id] if d.order_id else [])
        d.withdraws = [oid for oid in pending if not named or oid in named]
    return d


def _decide(u: Understanding, ctx: Context) -> Decision:
    lang = u.language

    def say(key, order=None, **kw):
        if order:
            kw = {"order_id": order["order_id"], "item": order["item"],
                  "status": status_word(order["status"], lang), **kw}
            if order["total_bdt"]:
                kw.setdefault("amount", money(order["total_bdt"], lang))
        return render(key, lang, **kw)

    def handover(reason, order=None):
        # "Nothing has been changed or refunded" may stop being true while a refund is on its way.
        moving = any(r["status"] != "pending_approval" and r["status"] != "rejected" for r in ctx.refunds.values())
        return Decision("handover", "queued", say("follow_up" if moving else "handover"),
                        order and order["order_id"], handover=reason)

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
    withdraws = u.intent == "withdraw" or (u.intent == "other" and negated(ctx.text))
    if u.intent == "policy_question" or (u.intent == "other" and not withdraws):
        return _answer(u, ctx, say, handover, lang)

    # --- which order? ---
    if withdraws:
        u = u.model_copy(update={"intent": "withdraw"})
    changes_something = u.intent not in ("order_status", "withdraw")
    typed = order_refs(ctx.text, ctx.orders)
    typed_before = {r for h in ctx.history for r in order_refs(h, ctx.orders)}
    order = None
    if typed:
        if len(typed) == 1:
            order = ctx.orders.get(typed[0])
            if order and withdraws and u.order_id in ctx.orders and u.order_id != typed[0]:
                return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
            if order and changes_something and not ctx.degraded and typed[0] not in order_refs(u.order_id or "", ctx.orders):
                # "Keep ORD-1031, cancel the other one": the number typed is not the order meant.
                return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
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
    elif withdraws and len(ctx.refunds) == 1:
        order = ctx.orders.get(next(iter(ctx.refunds)))

    if u.intent == "order_status":
        if order is None:
            return Decision("order_status", "answered", say("status_list", orders=listing()))
        if order["status"] == "unknown":
            return Decision("order_status", "answered", say("status_unknown", order), order["order_id"],
                            handover="order status is missing from the export")
        if refund := ctx.refunds.get(order["order_id"]):       # "where is my refund?" is often read as a status question
            return Decision("order_status", "answered", " ".join(
                [say("status_one", order), say(f"refund_exists_{refund['status']}", order)]), order["order_id"],
                handover="asks about a rejected refund" if refund["status"] == "rejected" else None)
        reply = say("status_one", order)
        if "delivery" in ctx.rules.answers and order["status"] in ("placed", "packed", "shipped"):
            reply += " " + getattr(ctx.rules.answers["delivery"], lang)
        return Decision("order_status", "answered", reply, order["order_id"])

    if order is None:
        return Decision(u.intent, "needs_info", say("which_order", orders=listing()))
    if withdraws or (u.intent in ("cancel", "refund") and negated(ctx.text)
                     and (order["status"] == "cancelled" or order["order_id"] in ctx.refunds)):
        return _withdraw(ctx, order, say)
    if u.intent in ("cancel", "refund") and negated(ctx.text):
        return Decision(u.intent, "needs_info", say("confirm_change", order), order["order_id"],
                        notes=["message may say NOT to do this"])
    if u.intent == "refund":
        return _refund(u, ctx, order, say, handover, lang)

    # --- cancel / address change ---
    if ctx.degraded:
        return handover(f"{u.intent} requested while the model was unavailable", order)
    if ctx.superseded:
        return Decision(u.intent, "refused", say("superseded", order), order["order_id"],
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
            d.reply += " " + say("follow_up")
        else:
            d.reply = say("cancelled_prepaid", order)
            d.refund = _row(order, "cancelled_before_shipping", ["policy does not state refund terms for this"])
    return d


def _withdraw(ctx, order, say) -> Decision:
    """ "Don't cancel", "no refund needed". Only a person can undo something, so the reply says what is true now."""
    oid, refund = order["order_id"], ctx.refunds.get(order["order_id"])
    status = refund and refund["status"]

    def person(reply, reason):
        return Decision("handover", "queued", f"{reply} {say('follow_up')}", oid, handover=reason)

    if status == "succeeded":
        return person(say("refund_exists_succeeded", order), "takes back a refund that was already sent")
    if status in ("approved", "needs_attention"):
        return person(say("withdraw_approved", order), "takes back a refund that is already approved")
    if order["status"] == "cancelled":
        return person(say("withdraw_cancelled", order), "wants to undo a cancellation")
    if status == "pending_approval":
        return Decision("withdraw", "pending_approval", say("withdraw_pending", order), oid)
    if status == "rejected":
        return Decision("withdraw", "answered", say("withdraw_rejected", order), oid)
    return Decision("withdraw", "answered", say("withdraw_nothing", order), oid)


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
    if ctx.degraded and oid not in order_refs(ctx.text, ctx.orders):
        return handover("possible refund request, no order number, no model available", order)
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
        if age is not None and timedelta(0) <= age < limit:      # sent before the order was placed: a wrong clock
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
    if rules.returns.condition and not _confirmed(ctx, oid, rules.returns.condition):
        notes.append(f"the customer's own words do not clearly say that the item is {rules.returns.condition.en}: ask them")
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


def _confirmed(ctx: Context, oid: str, condition) -> bool:
    """The model has read a confirmation. Money moves without a person only if the customer's words say it too."""
    about_this = [h for h in ctx.history if not (refs := order_refs(h, ctx.orders)) or oid in refs]
    questions = {render("refund_condition", x, order_id=oid, condition=getattr(condition, x)) for x in LANGS}
    if plain_yes(ctx.text) and ctx.last_reply in questions:      # we asked, they said yes: read it as our own words
        return condition_stated(condition.en, [*about_this, condition.en])
    return condition_stated(condition.en, [*about_this, ctx.text])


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
    """Policy questions get the brand's approved wording. The model's own words never reach a customer."""
    if u.intent == "other":
        return handover("message not understood while no model was available") if ctx.degraded else \
            Decision("other", "answered", say("help"))
    if u.policy_topics and all(t in ctx.rules.answers for t in u.policy_topics):
        wording = dict.fromkeys(getattr(ctx.rules.answers[t], lang) for t in u.policy_topics)
        return Decision("policy_question", "answered", " ".join(wording))
    if not ctx.policy_body:
        return handover("no policy in force")
    approved = dict.fromkeys(getattr(text, lang) for text in ctx.rules.answers.values())
    policy = "\n".join(f"- {x}" for x in approved) or ctx.policy_body
    return Decision("policy_question", "answered", say("policy_text", policy=policy),
                    handover="policy has no approved answer for this question")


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
