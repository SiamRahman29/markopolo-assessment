"""Message handling: store, wait for turn, understand, decide and commit in one transaction."""
import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from .cleaning import clean
from .config import TENANTS, Settings
from .db import Database
from .engine import Context, Decision, decide
from .model import ModelUnavailable, Understanding, understand_by_rules
from .policies import policy_at, seed
from .replies import render
from .text import has_bangla, normalize_phone, only_polite

log = logging.getLogger("support")
MAX_MODEL_CHARS = 2000
GIVE_UP_AFTER = 5       # attempts, then a person gets the message


class Event(BaseModel):
    event_id: str = Field(min_length=1, max_length=200)
    tenant: str
    sender: str = Field(alias="from")
    seq: int = Field(ge=0, le=2**31 - 1)
    sent_at: AwareDatetime
    text: str = Field(max_length=20000)

    @field_validator("tenant")
    @classmethod
    def _tenant(cls, v):
        if v not in TENANTS:
            raise ValueError("unknown tenant")
        return v

    @field_validator("sender")
    @classmethod
    def _sender(cls, v):
        if (phone := normalize_phone(v)) is None:
            raise ValueError("not a Bangladeshi mobile number")
        return phone

    @field_validator("text")
    @classmethod
    def _text(cls, v):
        return v.replace("\x00", "")   # Postgres cannot store NUL

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(
            [self.sender, self.seq, self.sent_at.timestamp(), self.text]).encode()).hexdigest()


class Conflict(Exception):
    """An event id was reused with different content."""


class Service:
    def __init__(self, settings: Settings, db: Database, model):
        self.s, self.db, self.model = settings, db, model

    async def bootstrap(self):
        """First start loads the export and seed policies. Later starts must not undo live changes."""
        await self.db.migrate()
        await self.load()

    async def load(self):
        async with self.db.system() as c:
            await seed(c)
            await c.execute("SELECT pg_advisory_xact_lock(7004)")
            if await (await c.execute("SELECT 1 FROM orders LIMIT 1")).fetchone():
                return
            orders, report = clean(self.s.orders_csv)
            async with c.cursor() as cur:
                await cur.executemany(
                    """INSERT INTO orders (tenant, order_id, phone, item, qty, total_bdt, order_date, status,
                                           payment, issues)
                       VALUES (%(tenant)s, %(order_id)s, %(phone)s, %(item)s, %(qty)s, %(total_bdt)s,
                               %(order_date)s, %(status)s, %(payment)s, %(issues)s)""", orders)
            log.info("loaded %d orders, %d undecided", len(orders), len(report["undecided"]))

    # --- entry points -------------------------------------------------------------------------------

    async def handle(self, e: Event) -> dict | None:
        """The reply for one webhook call, or None if another worker is still on it."""
        deadline = time.monotonic() + self.s.duplicate_wait_s
        while True:
            async with self.db.system() as c:
                claimed, row = await self._claim(c, e)
            if claimed:
                return await self._process(e, row["attempts"])
            if row["status"] == "done":
                return {**row["response"], "duplicate": True}
            if time.monotonic() > deadline:
                return None
            await asyncio.sleep(0.15)

    async def recover_one(self) -> bool:
        """Finish one message whose worker died. Its caller is gone, so the reply goes to `outbound`."""
        async with self.db.system() as c:
            row = await (await c.execute(
                """UPDATE events SET lease_until = now() + make_interval(secs => %s), attempts = attempts + 1
                   WHERE (tenant, event_id) = (
                     SELECT tenant, event_id FROM events
                     WHERE status = 'received' AND lease_until < now()
                     ORDER BY received_at FOR UPDATE SKIP LOCKED LIMIT 1)
                   RETURNING *""", (self.s.event_lease_s,))).fetchone()
        if row is None:
            return False
        e = Event.model_validate({"event_id": row["event_id"], "tenant": row["tenant"], "from": row["phone"],
                                  "seq": row["seq"], "sent_at": row["sent_at"], "text": row["body"]})
        response = await self._process(e, row["attempts"])
        async with self.db.system() as c:
            await c.execute("""INSERT INTO outbound (tenant, phone, dedupe_key, body) VALUES (%s, %s, %s, %s)
                               ON CONFLICT DO NOTHING""",
                            (e.tenant, e.sender, f"event:{e.event_id}", response["reply"]))
        return True

    # --- steps --------------------------------------------------------------------------------------

    async def _claim(self, c, e: Event) -> tuple[bool, dict]:
        h = e.fingerprint()
        row = await (await c.execute(
            """INSERT INTO events (tenant, event_id, phone, seq, sent_at, body, body_hash, lease_until)
               VALUES (%s, %s, %s, %s, %s, %s, %s, now() + make_interval(secs => %s))
               ON CONFLICT (tenant, event_id) DO UPDATE
                 SET lease_until = excluded.lease_until, attempts = events.attempts + 1
                 WHERE events.status = 'received' AND events.lease_until < now()
                   AND events.body_hash = excluded.body_hash
               RETURNING attempts""",
            (e.tenant, e.event_id, e.sender, e.seq, e.sent_at, e.text, h, self.s.event_lease_s))).fetchone()
        if row:
            return True, row
        row = await (await c.execute(
            "SELECT status, response, body_hash FROM events WHERE tenant = %s AND event_id = %s",
            (e.tenant, e.event_id))).fetchone()
        if row["body_hash"] != h:
            raise Conflict
        return False, row

    async def _wait_for_turn(self, e: Event):
        """Hold a message while an earlier one is missing (briefly) or still being processed."""
        start = time.monotonic()
        while (waited := time.monotonic() - start) < self.s.turn_wait_s:
            async with self.db.customer(e.tenant, e.sender) as c:
                r = await (await c.execute(
                    """SELECT coalesce(bool_or(seq < %(s)s AND status = 'received' AND lease_until > now()), false) AS busy,
                              coalesce(bool_or(seq = %(s)s - 1), false) AS previous_seen
                       FROM events""", {"s": e.seq})).fetchone()
            gap = e.seq > 1 and not r["previous_seen"] and waited < self.s.gap_wait_s
            if not gap and not r["busy"]:
                return
            await asyncio.sleep(0.1)

    async def _process(self, e: Event, attempt: int) -> dict:
        start = time.monotonic()
        try:
            await self._wait_for_turn(e)
            u, by, usage = await self._understand(e, attempt)
            return await self._decide_and_commit(e, u, by, usage, start, attempt)
        except BaseException:
            # Release so a redelivery or the recovery loop can retry, less often each time; nothing was committed.
            try:
                async with self.db.system() as c:
                    await c.execute("""UPDATE events SET lease_until = now() + make_interval(secs => least(2 ^ attempts, 300))
                                       WHERE tenant = %s AND event_id = %s AND status = 'received'""",
                                    (e.tenant, e.event_id))
            except Exception:
                log.warning("could not release event %s; its lease will expire", e.event_id)
            raise

    async def _snapshot(self, c, e: Event, lock=False) -> dict:
        orders = await (await c.execute(
            "SELECT * FROM orders ORDER BY order_id" + (" FOR UPDATE" if lock else ""))).fetchall()
        history = await (await c.execute(
            """SELECT body, response->>'reply' AS reply FROM events
               WHERE event_id <> %s AND seq <= %s AND sent_at > %s::timestamptz - interval '7 days'
               ORDER BY seq DESC, sent_at DESC LIMIT 6""", (e.event_id, e.seq, e.sent_at))).fetchall()
        return {"orders": {o["order_id"]: o for o in orders}, "history": history[::-1],
                "policy": await policy_at(c, e.tenant, e.sent_at)}

    async def _understand(self, e: Event, attempt: int) -> tuple[Understanding, str, dict]:
        async with self.db.customer(e.tenant, e.sender) as c:
            snap = await self._snapshot(c, e)
        async with self.db.system() as c:    # per brand and per customer, so nobody can use up another's share
            use = await (await c.execute(
                """SELECT coalesce(sum(cost_usd), 0) AS usd,
                          count(*) FILTER (WHERE phone = %s AND received_at > now() - interval '1 hour') AS messages
                   FROM events WHERE tenant = %s AND received_at > now() - interval '1 day'""",
                (e.sender, e.tenant))).fetchone()
        try:
            if attempt > 3:
                raise ModelUnavailable("message failed repeatedly, not retrying the model")
            if len(e.text) > MAX_MODEL_CHARS:
                raise ModelUnavailable("message too long for the model")
            if use["messages"] > self.s.model_messages_per_hour:
                raise ModelUnavailable("too many messages from this customer in an hour")
            if use["usd"] >= self.s.model_daily_budget_usd:
                raise ModelUnavailable("daily model budget reached")
            u, usage = await self.model.understand({
                "shop": TENANTS[e.tenant],
                "policy": snap["policy"]["body"],
                "orders": [{k: o[k] for k in ("order_id", "item", "qty", "total_bdt", "order_date", "status",
                                              "payment")} for o in snap["orders"].values()],
                "conversation": [{"customer": h["body"][:MAX_MODEL_CHARS], "shop": h["reply"]}
                                 for h in snap["history"]],
                "new_message": e.text})
            return u, "model", usage
        except ModelUnavailable as err:
            log.warning("fallback for %s/%s: %s", e.tenant, e.event_id, err)
            return understand_by_rules(e.text), "rules", {**err.usage, "fallback_reason": str(err)}

    async def _decide_and_commit(self, e, u, by, usage, start, attempt) -> dict:
        if has_bangla(e.text) != (u.language == "bn"):    # the script is a fact; do not take the model's word
            u.language = "bn" if has_bangla(e.text) else "en"
        async with self.db.customer(e.tenant, e.sender) as c:
            await c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{e.tenant}|{e.sender}",))
            mine = await (await c.execute(
                "SELECT status, response FROM events WHERE event_id = %s FOR UPDATE", (e.event_id,))).fetchone()
            if mine["status"] == "done":      # another worker took over and finished first
                return {**mine["response"], "duplicate": True}
            # Locked, so that nobody approves between our reading and our reply. Refunds first, then orders: the
            # refund worker locks them in that order too, and the opposite order could deadlock.
            refunds = {r["order_id"]: r for r in await (await c.execute(
                "SELECT * FROM refunds ORDER BY order_id FOR UPDATE")).fetchall()}
            snap = await self._snapshot(c, e, lock=True)     # fresh: the model call took seconds
            auto_total = (await (await c.execute(
                """SELECT coalesce(sum(amount_bdt), 0) AS bdt FROM refunds
                   WHERE decided_by = 'policy-engine' AND created_at > now() - interval '30 days'""")).fetchone())["bdt"]
            # A higher seq that was sent well before this message is a numbering fault. Without the time check, one
            # message with a huge seq would block this customer's changes for ever.
            later = await (await c.execute(
                "SELECT body FROM events WHERE seq > %s AND sent_at > %s::timestamptz - interval '10 minutes'",
                (e.seq, e.sent_at))).fetchall()
            superseded = any(not only_polite(x["body"]) for x in later)
            policy = snap["policy"]
            d = decide(u, Context(
                tenant=e.tenant, text=e.text, sent_at=e.sent_at, history=[h["body"] for h in snap["history"]],
                orders=snap["orders"], refunds=refunds, policy_body=policy["body"], rules=policy["rules"],
                superseded=superseded, degraded=by == "rules",
                last_reply=(snap["history"][-1]["reply"] or "") if snap["history"] else "",
                auto_refunded_bdt=auto_total))
            if attempt > GIVE_UP_AFTER:
                d = Decision("handover", "queued", render("follow_up", u.language),
                             handover=f"processing failed {attempt - 1} times")
            refund_id = await self._apply(c, e, d, u, policy["version"])

            response = {
                "event_id": e.event_id, "tenant": e.tenant, "duplicate": False, "reply": d.reply,
                "language": u.language,
                "action": {"type": d.action, "status": d.status, "order_id": d.order_id,
                           "refund_id": refund_id, "handover": d.handover is not None},
                "policy_version": policy["version"], "understood_by": usage.get("model", "rules") if by == "model" else "rules"}
            order = snap["orders"].get(d.order_id)
            await c.execute(
                """INSERT INTO audit_log (tenant, actor, action, event_id, order_id, refund_id, policy_version,
                                          inputs, outcome)
                   VALUES (%s, 'policy-engine', %s, %s, %s, %s, %s, %s, %s)""",
                (e.tenant, f"reply.{d.action}", e.event_id, d.order_id, refund_id, policy["version"],
                 Jsonb({"text": e.text, "seq": e.seq, "sent_at": e.sent_at, "understood_by": usage,
                        "understanding": u.model_dump(), "order_before": order, "superseded": superseded}),
                 Jsonb({"status": d.status, "reply": d.reply, "change": d.change, "refund": d.refund,
                        "handover": d.handover, "notes": d.notes, "withdraws": d.withdraws})))
            await c.execute(
                """UPDATE events SET status = 'done', done_at = now(), response = %s, model_usage = %s,
                          cost_usd = %s, latency_ms = %s WHERE event_id = %s""",
                (Jsonb(response), Jsonb(usage), usage.get("cost_usd", 0),
                 int((time.monotonic() - start) * 1000), e.event_id))
            return response

    async def _apply(self, c, e: Event, d: Decision, u: Understanding, policy_version: int) -> str | None:
        if d.change:
            column, value = ("status", "cancelled") if d.change[0] == "cancel" else ("address", d.change[1])
            await c.execute(f"UPDATE orders SET {column} = %s, updated_at = now() WHERE order_id = %s",
                            (value, d.order_id))
        if d.withdraws:
            await c.execute(
                """UPDATE refunds SET withdrawals = withdrawals || %s, updated_at = now()
                   WHERE order_id = ANY (%s) AND status = 'pending_approval'""",
                (Jsonb([{"at": e.sent_at, "event_id": e.event_id, "text": e.text}]), d.withdraws))
        if d.handover:
            await c.execute(
                """INSERT INTO handovers (tenant, phone, entries) VALUES (%s, %s, %s)
                   ON CONFLICT (tenant, phone) WHERE status = 'open'
                   DO UPDATE SET entries = handovers.entries || excluded.entries, updated_at = now()""",
                (e.tenant, e.sender, Jsonb([{"at": datetime.now().astimezone(), "event_id": e.event_id,
                                             "order_id": d.order_id, "reason": d.handover, "text": e.text}])))
        if not d.refund:
            return None
        r, auto = d.refund, d.refund["auto"]
        row = await (await c.execute(
            """INSERT INTO refunds (tenant, order_id, phone, amount_bdt, status, reason, notes, photo_required,
                                    policy_version, event_id, language, decided_by, decided_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END)
               RETURNING id""",
            (e.tenant, r["order_id"], e.sender, r["amount_bdt"], "approved" if auto else "pending_approval",
             r["reason"], r["notes"], r["photo_required"], policy_version, e.event_id, u.language,
             "policy-engine" if auto else None, auto))).fetchone()
        return str(row["id"])
