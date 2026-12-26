"""50 messages at once including duplicates, then two approvers clicking every refund at the same moment."""
import asyncio
import random
import sys
import time
from collections import Counter

import httpx2
from harness import System, event, report


async def main():
    s = System("load", 8110)
    try:
        delivered = s.sql("""SELECT * FROM orders WHERE status = 'delivered' AND payment <> 'COD'
                             AND total_bdt IS NOT NULL AND tenant <> 'greenleaf' ORDER BY tenant, order_id LIMIT 12""")
        lookups = s.sql("SELECT * FROM orders WHERE status = 'shipped' ORDER BY tenant, order_id LIMIT 18")
        seqs, unique = Counter(), []
        for i, o in enumerate(delivered + lookups):
            seqs[o["tenant"], o["phone"]] += 1
            text = (f"I changed my mind, unworn with tags, sealed box, refund {o['order_id']}" if i < 12 else f"where is {o['order_id']}?")
            unique.append(event(f"load-{i}", o, text, seqs[o["tenant"], o["phone"]]))
        batch = unique + random.sample(unique[:12], 8) * 2 + unique[12:16]
        random.shuffle(batch)
        assert len(batch) == 50

        async with httpx2.AsyncClient(base_url=s.url, timeout=60, limits=httpx2.Limits(max_connections=100)) as c:
            async def send(e):
                t = time.monotonic()
                r = await c.post("/webhook", json=e)
                return e["event_id"], r, time.monotonic() - t
            start = time.monotonic()
            results = await asyncio.gather(*(send(e) for e in batch))
            wall = time.monotonic() - start
            replies = {}
            for eid, r, _ in results:
                replies.setdefault(eid, set()).add(r.json().get("reply"))

            pending = (await c.get("/api/refunds", headers={"Authorization": "Bearer t-rina"})).json()
            async def click(token, r):
                return (await c.post(f"/api/refunds/{r['id']}/approve", headers={"Authorization": f"Bearer {token}"},
                                     json={"photo_checked": True})).status_code
            clicks = await asyncio.gather(*(click(t, r) for r in pending for t in ("t-rina", "t-sami")))

        settle = time.monotonic()
        while time.monotonic() - settle < 120 and s.sql("SELECT 1 FROM refunds WHERE status = 'approved'"):
            await asyncio.sleep(0.5)
        settled = time.monotonic() - settle
        rows, paid = s.sql("SELECT * FROM refunds"), s.provider_refunds()
        per_order = Counter((p["tenant"], p["order_id"]) for p in paid)
        times = sorted(t for *_, t in results)
        return report("loadtest", "Load test", [
            ("All 50 messages answered with HTTP 200", all(r.status_code == 200 for _, r, _ in results)),
            ("Every copy of a duplicate got the same reply", all(len(v) == 1 for v in replies.values())),
            ("One stored event and one decision per message",
             s.sql("SELECT count(*) n FROM events")[0]["n"] == 30
             and s.sql("SELECT count(*) n FROM audit_log WHERE action LIKE 'reply.%%'")[0]["n"] == 30),
            ("Double clicks: exactly one approver wins each refund",
             bool(pending) and clicks.count(200) == clicks.count(409) == len(pending)),
            ("Every approved refund reached 'succeeded'", {r["status"] for r in rows} == {"succeeded"}),
            ("Provider holds exactly one refund per order, right amount",
             set(per_order.values()) == {1} and {(p["tenant"], p["order_id"], p["amount_bdt"]) for p in paid}
             == {(r["tenant"], r["order_id"], r["amount_bdt"]) for r in rows}),
        ], [("Messages sent at once", "50 (30 different, 20 duplicates; model stand-in takes about 1.5 s)"),
            ("Wall time for all 50", f"{wall:.1f} s"),
            ("Latency p50 / p95 / max", f"{times[25]:.2f} / {times[47]:.2f} / {times[-1]:.2f} s"),
            ("Refunds requested / waiting for approval", f"{len(rows)} / {len(pending)}"),
            ("Payment attempts needed", sum(r["attempts"] for r in rows)),
            ("Time to settle all refunds", f"{settled:.0f} s")])
    finally:
        s.stop()


sys.exit(asyncio.run(main()))
