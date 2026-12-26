"""HTTP API."""
import asyncio
import base64
import hashlib
import hmac
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .config import TENANTS, Settings
from .db import Database
from .model import build
from .policies import PolicyIn, add_version
from .refunds import RefundWorker, forever, notify
from .service import Conflict, Event, Service
from .text import has_bangla

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("support")


class Staff(BaseModel):
    name: str
    tenants: list[str]


class Decision(BaseModel):
    note: str = Field(default="", max_length=500)
    photo_checked: bool = False
    withdrawals_seen: int = Field(default=0, ge=0, le=2**31 - 1)    # how many of the refund's `withdrawals` you have read


def create_app(settings: Settings | None = None, model=None, background=True) -> FastAPI:
    s = settings or Settings()
    db = Database(s.database_url)
    service = Service(s, db, model or build(s))

    @asynccontextmanager
    async def lifespan(app):
        await db.open()
        await service.bootstrap()
        worker = RefundWorker(s, db)
        app.state.worker = worker
        tasks = [] if not background else [
            *(asyncio.create_task(forever(worker.run_one, 0.5)) for _ in range(s.refund_workers)),
            asyncio.create_task(forever(service.recover_one, 2))]
        yield
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await worker.http.aclose()
        await db.close()

    app = FastAPI(title="Support agent", lifespan=lifespan)
    app.state.db, app.state.service = db, service

    @app.middleware("http")
    async def limit_size(request: Request, call_next):
        size = request.headers.get("content-length", "")
        if request.method == "POST" and not (size.isdigit() and int(size) <= 100_000):
            return JSONResponse({"detail": "send a body of at most 100 kB with Content-Length"}, 413)
        return await call_next(request)

    # --- customers -------------------------------------------------------------------------------------

    @app.post("/webhook")
    async def webhook(event: Event, x_webhook_token: Annotated[str, Header()] = ""):
        if s.webhook_token and not hmac.compare_digest(x_webhook_token.encode(), s.webhook_token.encode()):
            raise HTTPException(401, "bad webhook token")
        try:
            response = await service.handle(event)
        except Conflict:
            raise HTTPException(409, "event_id was already used for a different message") from None
        except Exception:
            log.exception("event %s/%s failed", event.tenant, event.event_id)
            response = None
        if response is not None:
            return response
        # Not finished. The status asks the channel to redeliver; if we stored the event, we also finish it.
        reply = ("আপনার মেসেজটি এই মুহূর্তে শেষ করতে পারিনি। কিছু পরিবর্তন বা রিফান্ড হয়েছে বলে ধরে নেবেন না; আমরা আবার চেষ্টা করছি।"
                 if has_bangla(event.text) else
                 "We could not finish handling your message just now. Please do not assume anything was changed or "
                 "refunded; we are trying again and will reply here.")
        return JSONResponse({"event_id": event.event_id, "tenant": event.tenant, "duplicate": False,
                             "reply": reply, "action": {"type": "none", "status": "retry"}}, 503,
                            headers={"Retry-After": "5"})

    # --- staff -----------------------------------------------------------------------------------------

    def staff(authorization: Annotated[str, Header()] = "") -> Staff:
        given = authorization.removeprefix("Bearer ").encode()
        for token, who in s.staff_tokens.items():
            if hmac.compare_digest(token.encode(), given):
                return Staff(**who)
        raise HTTPException(401, "staff token required")

    Who = Annotated[Staff, Depends(staff)]

    def _html_page(filename: str) -> HTMLResponse:
        content = Path(__file__).with_name(filename).read_text()
        # Only the page's own script and style may run, so customer text can never become code.
        allowed = {tag: "sha256-" + base64.b64encode(hashlib.sha256(
            content.split(f"<{tag}>")[1].split(f"</{tag}>")[0].encode()).digest()).decode()
            for tag in ("script", "style")}
        return HTMLResponse(content, headers={
            "Content-Security-Policy": f"default-src 'none'; connect-src 'self'; script-src '{allowed['script']}'; "
                                       f"style-src '{allowed['style']}'; base-uri 'none'; form-action 'none'; "
                                       "frame-ancestors 'none'",
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"})

    approvals_html = _html_page("approvals.html")
    playground_html = _html_page("playground.html")

    @app.get("/", response_class=HTMLResponse)
    @app.get("/playground", response_class=HTMLResponse)
    async def playground_page():
        return playground_html

    @app.get("/approvals", response_class=HTMLResponse)
    async def approvals_page():
        return approvals_html

    @app.get("/api/refunds")
    async def refunds(who: Who, status: str = "pending_approval"):
        async with db.staff(who.tenants) as c:
            return await (await c.execute(
                """SELECT r.*, o.item, o.qty, o.order_date, o.status AS order_status, o.payment,
                          e.body AS customer_message,
                          (SELECT coalesce(jsonb_agg(jsonb_build_object('at', l.sent_at, 'text', l.body)
                                                     ORDER BY l.seq, l.sent_at), '[]')
                           FROM (SELECT * FROM events x
                                 WHERE x.tenant = r.tenant AND x.phone = r.phone AND x.event_id <> r.event_id
                                   AND (x.seq > e.seq OR x.received_at > r.created_at)
                                 ORDER BY x.received_at DESC LIMIT 5) l) AS later_messages
                   FROM refunds r JOIN orders o USING (tenant, order_id)
                   JOIN events e USING (tenant, event_id)
                   WHERE r.status = %s ORDER BY r.created_at LIMIT 200""", (status,))).fetchall()

    @app.post("/api/refunds/{refund_id}/{verb}")
    async def decide_refund(refund_id: UUID, verb: Literal["approve", "reject", "retry"], body: Decision, who: Who):
        """The WHERE clause is the lock: of two people clicking at once, exactly one changes the row."""
        actor = f"staff:{who.name}"
        before, after = {"approve": ("pending_approval", "approved"), "reject": ("pending_approval", "rejected"),
                         "retry": ("needs_attention", "approved")}[verb]
        async with db.staff(who.tenants) as c:
            if verb == "approve":
                r = await (await c.execute("SELECT photo_required FROM refunds WHERE id = %s", (refund_id,))).fetchone()
                if r and r["photo_required"] and not body.photo_checked:
                    raise HTTPException(422, "policy requires a photo: confirm photo_checked")
            # A withdrawal that arrived after the page was opened must stop the click, in the same statement.
            seen = body.withdrawals_seen if verb == "approve" else 2**31 - 1
            r = await (await c.execute(
                """UPDATE refunds SET status = %s, decided_by = %s, decided_at = now(), updated_at = now(),
                          next_attempt_at = now(), lease_until = NULL, attempts = 0
                   WHERE id = %s AND status = %s AND jsonb_array_length(withdrawals) <= %s RETURNING *""",
                (after, actor, refund_id, before, seen))).fetchone()
            if r is None:
                now = await (await c.execute(
                    "SELECT status, decided_by, decided_at FROM refunds WHERE id = %s", (refund_id,))).fetchone()
                if now is None:
                    raise HTTPException(404, "no such refund")
                if now["status"] == before:
                    raise HTTPException(409, "the customer may want to withdraw this request: read their new message, "
                                             "then approve with withdrawals_seen set to the number you have read")
                raise HTTPException(409, f"already {now['status']} by {now['decided_by']} at {now['decided_at']}")
            if verb == "reject":
                await notify(c, r, "refund_closed" if r["withdrawals"] else "refund_rejected")
            await c.execute(
                """INSERT INTO audit_log (tenant, actor, action, event_id, order_id, refund_id, policy_version,
                                          inputs, outcome)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (r["tenant"], actor, f"refund.{verb}", r["event_id"], r["order_id"], refund_id, r["policy_version"],
                 Jsonb({**body.model_dump(), "amount_bdt": r["amount_bdt"], "notes": r["notes"]}),
                 Jsonb({"status": after})))
        return {"id": refund_id, "status": after, "decided_by": actor}

    @app.get("/api/handovers")
    async def handovers(who: Who):
        async with db.staff(who.tenants) as c:
            return await (await c.execute(
                "SELECT * FROM handovers WHERE status = 'open' ORDER BY created_at LIMIT 200")).fetchall()

    @app.post("/api/handovers/{handover_id}/close")
    async def close_handover(handover_id: UUID, body: Decision, who: Who):
        async with db.staff(who.tenants) as c:
            r = await (await c.execute(
                """UPDATE handovers SET status = 'closed', closed_by = %s, updated_at = now()
                   WHERE id = %s AND status = 'open' RETURNING tenant""",
                (f"staff:{who.name}", handover_id))).fetchone()
            if r is None:
                raise HTTPException(409, "not open")
            await c.execute("INSERT INTO audit_log (tenant, actor, action, inputs) VALUES (%s, %s, 'handover.closed', %s)",
                            (r["tenant"], f"staff:{who.name}", Jsonb({"handover_id": handover_id, "note": body.note})))
        return {"status": "closed"}

    @app.get("/api/audit")
    async def audit(who: Who, order_id: str | None = None, event_id: str | None = None,
                    refund_id: UUID | None = None, limit: Annotated[int, Query(le=500)] = 100):
        async with db.staff(who.tenants) as c:
            return await (await c.execute(
                """SELECT * FROM audit_log WHERE (%(o)s::text IS NULL OR order_id = %(o)s)
                     AND (%(e)s::text IS NULL OR event_id = %(e)s) AND (%(r)s::uuid IS NULL OR refund_id = %(r)s)
                   ORDER BY id DESC LIMIT %(n)s""",
                {"o": order_id, "e": event_id, "r": refund_id, "n": limit})).fetchall()

    @app.get("/api/outbound")
    async def outbound(who: Who, after: int = 0):
        """Messages for the channel to send. Poll with the last id seen; de-duplicate on dedupe_key."""
        async with db.staff(who.tenants) as c:
            return await (await c.execute(
                "SELECT * FROM outbound WHERE id > %s ORDER BY id LIMIT 200", (after,))).fetchall()

    @app.get("/api/policies")
    async def policies(who: Who):
        async with db.staff(who.tenants) as c:
            return await (await c.execute("SELECT * FROM policies ORDER BY tenant, version DESC")).fetchall()

    @app.post("/api/policies", status_code=201)
    async def add_policy(policy: PolicyIn, who: Who):
        if policy.tenant not in who.tenants or policy.tenant not in TENANTS:
            raise HTTPException(403, "not your brand")
        async with db.staff(who.tenants) as c:
            version = await add_version(c, policy, f"staff:{who.name}")
        # Allowed, because earlier decisions keep the version they used, but the author should know.
        backdated = policy.effective_from < datetime.now(UTC) - timedelta(minutes=5)
        return {"tenant": policy.tenant, "version": version, "backdated": backdated}

    @app.get("/api/metrics")
    async def metrics(who: Who):
        async with db.staff(who.tenants) as c:
            return await (await c.execute(
                """SELECT e.tenant, count(*) AS messages, count(*) FILTER (WHERE e.status = 'received') AS unfinished,
                          count(*) FILTER (WHERE e.response->>'understood_by' = 'rules') AS without_model,
                          round(avg(e.cost_usd), 6)::float AS avg_cost_usd,
                          percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
                          percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
                          (SELECT count(*) FROM refunds r WHERE r.tenant = e.tenant AND r.status = 'pending_approval')
                            AS pending_approvals,
                          (SELECT count(*) FROM refunds r WHERE r.tenant = e.tenant AND r.status = 'needs_attention')
                            AS refunds_needing_attention
                   FROM events e WHERE received_at > now() - interval '1 day' GROUP BY e.tenant ORDER BY 1"""
            )).fetchall()

    # --- operations ------------------------------------------------------------------------------------

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "release": os.environ.get("RELEASE", "dev")}

    @app.get("/readyz")
    async def readyz(request: Request):
        try:
            async with db.system() as c:
                await c.execute("SELECT 1")
        except Exception:
            raise HTTPException(503, "database unavailable") from None
        return {"ok": True}

    return app
