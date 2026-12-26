"""Two copies of the service on one database while things break: random SIGKILLs of either copy, the database
refusing connections, a model that fails a third of the time, and the same messages sent to both copies.

Afterwards: every message has one stored answer, every refund was paid exactly once."""
import asyncio
import os
import random
import sys
import time
from collections import Counter

import httpx2
import psycopg
from harness import SERVER, System, event, report

SEED = int(os.environ.get("CHAOS_SEED", random.randrange(10**6)))


async def main():
    rnd = random.Random(SEED)
    s = System("chaos", 8130, model_delay="0.6", fail_rate="0.33")
    second = s.start_copy(8135)
    apps = [[s.app, s.port], [second, 8135]]
    try:
        orders = s.sql("""SELECT * FROM orders WHERE status = 'delivered' AND payment <> 'COD' AND total_bdt IS NOT NULL
                          AND tenant <> 'greenleaf' ORDER BY tenant, order_id LIMIT 14""")
        seq, messages = Counter(), []
        for i, o in enumerate(orders):
            for text in (f"I changed my mind, unworn with tags, sealed box, refund {o['order_id']}", f"where is {o['order_id']}?"):
                seq[o["tenant"], o["phone"]] += 1
                messages.append(event(f"chaos-{i}-{len(messages)}", o, text, seq[o["tenant"], o["phone"]]))
        stats, stop = Counter(), time.monotonic() + 22
        head = {"Authorization": "Bearer t-rina"}

        async with httpx2.AsyncClient(timeout=25, limits=httpx2.Limits(max_connections=200)) as c:
            async def deliver(e):
                """A channel that redelivers until it gets a 200, to either copy, sometimes twice at once."""
                await asyncio.sleep(rnd.uniform(0, 14))
                end = time.monotonic() + 100
                while time.monotonic() < end:
                    ports = rnd.sample([a[1] for a in apps], rnd.choice([1, 2]))
                    got = await asyncio.gather(*(c.post(f"http://127.0.0.1:{p}/webhook", json=e) for p in ports),
                                               return_exceptions=True)
                    if any(isinstance(r, httpx2.Response) and r.status_code == 200 for r in got):
                        return {r.json()["reply"] for r in got if isinstance(r, httpx2.Response) and r.status_code == 200}
                    stats["redeliveries"] += 1
                    await asyncio.sleep(1)
                return None

            async def approve():
                while time.monotonic() < stop + 100:
                    try:
                        for r in (await c.get(f"http://127.0.0.1:{rnd.choice(apps)[1]}/api/refunds", headers=head)).json():
                            await asyncio.gather(*(c.post(f"http://127.0.0.1:{a[1]}/api/refunds/{r['id']}/approve", json={},
                                                          headers=head) for a in apps), return_exceptions=True)
                    except (httpx2.HTTPError, ValueError, TypeError):
                        pass
                    await asyncio.sleep(0.5)

            async def kill():
                while time.monotonic() < stop:
                    await asyncio.sleep(rnd.uniform(2, 5))
                    victim = rnd.choice(apps)
                    victim[0].kill()
                    victim[0].wait()
                    stats["kills"] += 1
                    await asyncio.sleep(0.5)
                    victim[0] = s.launch(victim[1])

            async def database_outage():
                await asyncio.sleep(8)
                with psycopg.connect(f"{SERVER}/postgres", autocommit=True) as pg:
                    pg.execute('ALTER DATABASE chaos_test ALLOW_CONNECTIONS false')
                    try:
                        pg.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'chaos_test'")
                        await asyncio.sleep(3)
                    finally:
                        pg.execute('ALTER DATABASE chaos_test ALLOW_CONNECTIONS true')
                stats["database outages"] += 1

            approver = asyncio.create_task(approve())
            replies, *_ = await asyncio.gather(asyncio.gather(*(deliver(e) for e in messages)), kill(), database_outage())
            settle = time.monotonic()
            while time.monotonic() - settle < 110 and (
                    s.sql("SELECT 1 FROM refunds WHERE status IN ('approved', 'pending_approval')")
                    or s.sql("SELECT 1 FROM events WHERE status = 'received'")):
                await asyncio.sleep(0.5)
            settled = time.monotonic() - settle
            approver.cancel()

        rows, paid = s.sql("SELECT * FROM refunds"), s.provider_refunds()
        per_order = Counter((p["tenant"], p["order_id"]) for p in paid)
        decisions = Counter((r["tenant"], r["event_id"]) for r in s.sql(
            "SELECT tenant, event_id FROM audit_log WHERE action LIKE 'reply.%%'"))
        approvals = Counter(r["refund_id"] for r in s.sql(
            "SELECT refund_id FROM audit_log WHERE action = 'refund.approve'"))
        told = s.sql("SELECT count(*) n FROM outbound WHERE dedupe_key LIKE 'refund_done:%%'")[0]["n"]
        return report("chaostest", "Chaos test", [
            ("Every message was answered in the end", all(replies)),
            ("Copies of a message always got the same reply", all(len(r) == 1 for r in replies if r)),
            ("Exactly one decision per message", len(decisions) == len(messages) and set(decisions.values()) == {1}),
            ("Every refund finished", bool(rows) and {r["status"] for r in rows} == {"succeeded"}),
            ("Provider holds exactly one refund per order, right amount",
             set(per_order.values()) == {1} and {(p["tenant"], p["order_id"], p["amount_bdt"]) for p in paid}
             == {(r["tenant"], r["order_id"], r["amount_bdt"]) for r in rows}),
            ("Each refund was approved once and each customer told once",
             set(approvals.values()) <= {1} and told == len(rows)),
        ], [("Random seed (`CHAOS_SEED`)", SEED), ("Copies of the service", 2), ("Messages", len(messages)),
            ("SIGKILLs", stats["kills"]), ("Database outages (3 s)", stats["database outages"]),
            ("Redeliveries needed", stats["redeliveries"]), ("Refunds paid", len(rows)),
            ("Payment attempts", sum(r["attempts"] for r in rows)), ("Time to settle afterwards", f"{settled:.0f} s")])
    finally:
        s.stop()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
