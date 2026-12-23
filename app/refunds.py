"""Sends approved refunds to the payment provider.

Why an order cannot be paid twice, and nothing approved is lost:
  * one row per order (UNIQUE), committed before any call, so a crash leaves a record to resume;
  * the idempotency key depends only on brand and order, so every retry by any worker is the same request;
  * each attempt first asks the provider whether the money already moved, and does not send if it cannot ask;
  * a timeout means "unknown", never "failed".
"""
import asyncio
import logging
import random

import httpx2
from psycopg.types.json import Jsonb

from .config import Settings
from .db import Database
from .replies import money, render

log = logging.getLogger("support.refunds")


class RefundWorker:
    def __init__(self, settings: Settings, db: Database, client: httpx2.AsyncClient | None = None):
        assert settings.refund_lease_s > settings.payment_timeout_s + 5, "lease must outlive one attempt"
        self.s, self.db = settings, db
        self.http = client or httpx2.AsyncClient(base_url=settings.payments_url)

    async def run_one(self) -> bool:
        async with self.db.system() as c:
            r = await (await c.execute(
                """UPDATE refunds SET attempts = attempts + 1, updated_at = now(),
                          lease_until = now() + make_interval(secs => %s)
                   WHERE id = (SELECT id FROM refunds
                               WHERE status = 'approved' AND next_attempt_at <= now()
                                 AND (lease_until IS NULL OR lease_until < now())
                               ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1)
                   RETURNING *""", (self.s.refund_lease_s,))).fetchone()
            if r is None:
                return False
            await self._audit(c, r, "refund.attempt", {"attempt": r["attempts"]})
        outcome, detail = await self._attempt(r)
        await self._finish(r, outcome, detail)
        return True

    async def _attempt(self, r) -> tuple[str, str]:
        """('succeeded', provider id) | ('retry', why) | ('needs_attention', why)"""
        body = {"tenant": r["tenant"], "order_id": r["order_id"], "amount_bdt": r["amount_bdt"]}
        try:
            seen = await self.http.get("/refunds", timeout=5, params={
                "tenant": r["tenant"], "order_id": r["order_id"]})
            seen.raise_for_status()
            rows = seen.json()["refunds"]
        except (httpx2.HTTPError, ValueError, KeyError) as e:
            return "retry", f"lookup failed, nothing sent: {type(e).__name__}"
        if rows:
            if len(rows) == 1 and rows[0]["amount_bdt"] == r["amount_bdt"]:
                return "succeeded", rows[0]["refund_id"]
            return "needs_attention", f"provider already holds different refunds for this order: {rows}"
        try:
            p = await self.http.post("/refund", json=body, timeout=self.s.payment_timeout_s, headers={
                "Idempotency-Key": f"refund:{r['tenant']}:{r['order_id']}"})
        except httpx2.HTTPError as e:
            return "retry", f"outcome unknown, will look it up: {type(e).__name__}"
        if p.status_code == 429 or p.status_code >= 500:
            return "retry", f"provider answered {p.status_code}"
        try:
            answer = p.json()
            if p.status_code == 200 and all(answer[k] == v for k, v in body.items()):
                return "succeeded", answer["refund_id"]
        except (ValueError, KeyError, TypeError):
            return "retry", "unreadable answer, will look it up"
        return "needs_attention", f"provider answered {p.status_code}: {p.text[:200]}"

    async def _finish(self, r, outcome, detail):
        if outcome == "retry" and r["attempts"] >= self.s.refund_max_attempts:
            outcome, detail = "needs_attention", f"gave up after {r['attempts']} attempts; last: {detail}"
        async with self.db.system() as c:
            if outcome == "retry":
                delay = min(2 ** min(r["attempts"], 6), 60) * random.uniform(0.5, 1)
                await c.execute(
                    """UPDATE refunds SET lease_until = NULL, last_error = %s, updated_at = now(),
                              next_attempt_at = now() + make_interval(secs => %s)
                       WHERE id = %s AND status = 'approved' AND attempts = %s""",
                    (detail, delay, r["id"], r["attempts"]))
                await self._audit(c, r, "refund.retry", {"error": detail})
                return
            ok = outcome == "succeeded"
            changed = await (await c.execute(
                """UPDATE refunds SET status = %s, lease_until = NULL, updated_at = now(),
                          provider_refund_id = %s, last_error = %s
                   WHERE id = %s AND status = 'approved' RETURNING id""",
                (outcome, detail if ok else None, None if ok else detail, r["id"]))).fetchone()
            if not changed:      # another worker recorded the result first
                return
            if ok:
                await c.execute("""UPDATE orders SET status = 'refunded', updated_at = now()
                                   WHERE tenant = %s AND order_id = %s""", (r["tenant"], r["order_id"]))
            await notify(c, r, "refund_done" if ok else "refund_exists_needs_attention")
            await self._audit(c, r, f"refund.{outcome}", {"provider_refund_id" if ok else "error": detail})
        if not ok:
            log.error("refund %s needs attention: %s", r["id"], detail)

    async def _audit(self, c, r, action, outcome):
        await c.execute(
            """INSERT INTO audit_log (tenant, actor, action, event_id, order_id, refund_id, policy_version,
                                      inputs, outcome)
               VALUES (%s, 'refund-worker', %s, %s, %s, %s, %s, %s, %s)""",
            (r["tenant"], action, r["event_id"], r["order_id"], r["id"], r["policy_version"],
             Jsonb({"amount_bdt": r["amount_bdt"], "decided_by": r["decided_by"]}), Jsonb(outcome)))


async def notify(c, r, template: str):
    """Queue a customer message about a refund. The key makes a repeat harmless."""
    text = render(template, r["language"], order_id=r["order_id"], amount=money(r["amount_bdt"], r["language"]))
    await c.execute("""INSERT INTO outbound (tenant, phone, dedupe_key, body) VALUES (%s, %s, %s, %s)
                       ON CONFLICT DO NOTHING""", (r["tenant"], r["phone"], f"{template}:{r['id']}", text))


async def forever(step, idle_s: float):
    """Run `step` again and again; an error is logged and never stops the loop."""
    while True:
        try:
            busy = await step()
        except Exception:
            log.exception("background step failed")
            busy = False
        if not busy:
            await asyncio.sleep(idle_s)
