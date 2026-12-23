"""SIGKILL the service at the worst moment, restart it, and check that everything finishes exactly once.

The kill happens when the provider has moved the money but the service has not recorded it, while a customer
message is also half processed."""
import sys
import threading
import time
from collections import Counter

import httpx2
from harness import System, event, report


def main():
    s = System("crash", 8120, model_delay="3")
    try:
        orders = s.sql("""SELECT * FROM orders WHERE status = 'delivered' AND payment <> 'COD'
                          AND total_bdt IS NOT NULL ORDER BY tenant, order_id LIMIT 16""")
        # Refunds already waiting for approval, as if customers had asked earlier.
        for i, o in enumerate(orders):
            s.sql("""INSERT INTO events (tenant, event_id, phone, seq, sent_at, body, body_hash, lease_until, status)
                     VALUES (%s, %s, %s, 1, now(), 'refund', '', now(), 'done') RETURNING 1""",
                  o["tenant"], f"old-{i}", o["phone"])
            s.sql("""INSERT INTO refunds (tenant, order_id, phone, amount_bdt, status, reason, policy_version, event_id, language)
                     VALUES (%s, %s, %s, %s, 'pending_approval', 'test', 1, %s, 'en') RETURNING 1""",
                  o["tenant"], o["order_id"], o["phone"], o["total_bdt"], f"old-{i}")
        for r in s.sql("SELECT id FROM refunds"):
            httpx2.post(f"{s.url}/api/refunds/{r['id']}/approve", json={}, timeout=10,
                        headers={"Authorization": "Bearer t-rina"}).raise_for_status()

        def paid_but_unrecorded():
            done = {(r["tenant"], r["order_id"]) for r in s.sql("SELECT * FROM refunds WHERE status = 'succeeded'")}
            return {(p["tenant"], p["order_id"]) for p in s.provider_refunds()} - done

        # Wait for a payment that stays unrecorded for a second: one of the provider's 12-second answers.
        caught = set()
        while not caught:
            first = paid_but_unrecorded()
            time.sleep(1)
            caught = first & paid_but_unrecorded()
            if not caught and not s.sql("SELECT 1 FROM refunds WHERE status = 'approved'"):
                return None                  # the provider was never slow, so there is nothing to test yet

        msg = event("mid-crash", s.sql("SELECT * FROM orders WHERE order_id = 'ORD-2003'")[0], "where is ORD-2003?")
        def send():
            try:
                httpx2.post(s.url + "/webhook", json=msg, timeout=30)
            except httpx2.HTTPError:
                pass
        t = threading.Thread(target=send)
        t.start()
        time.sleep(1)                        # the message is stored, the model has not answered
        lost = caught & paid_but_unrecorded()
        s.kill()
        t.join()
        unfinished = s.sql("SELECT count(*) n FROM refunds WHERE status = 'approved'")[0]["n"]
        half = s.sql("SELECT status FROM events WHERE event_id = 'mid-crash'")

        s.start()
        restarted = time.monotonic()
        while time.monotonic() - restarted < 150 and (
                s.sql("SELECT 1 FROM refunds WHERE status = 'approved'")
                or s.sql("SELECT 1 FROM events WHERE status = 'received'")
                or not s.sql("SELECT 1 FROM outbound WHERE dedupe_key = 'event:mid-crash'")):
            time.sleep(0.5)
        recovery = time.monotonic() - restarted
        rows, paid = s.sql("SELECT * FROM refunds"), s.provider_refunds()
        per_order = Counter((p["tenant"], p["order_id"]) for p in paid)
        again = httpx2.post(s.url + "/webhook", json=msg, timeout=30).json()
        return report("crashtest", "Crash test", [
            ("Killed while money had moved but was not recorded", bool(lost)),
            ("Killed while a customer message was half processed", bool(half) and half[0]["status"] == "received"),
            ("Every refund finished after restart", {r["status"] for r in rows} == {"succeeded"}),
            ("Provider holds exactly one refund per order", len(per_order) == len(rows) and set(per_order.values()) == {1}),
            ("Each customer told exactly once", s.sql(
                "SELECT count(*) n FROM outbound WHERE dedupe_key LIKE 'refund_done:%%'")[0]["n"] == len(rows)),
            ("The half-processed message was answered through outbound",
             bool(s.sql("SELECT 1 FROM outbound WHERE dedupe_key = 'event:mid-crash'"))),
            ("Redelivering it returns the stored reply", again.get("duplicate") is True),
        ], [("Refunds approved before the kill", len(rows)), ("Not finished at the kill", unfinished),
            ("Paid at the provider but unrecorded at the kill", len(lost)),
            ("Time from restart to everything finished", f"{recovery:.0f} s")])
    finally:
        s.stop()


# Only the set-up is repeated, when chance did not produce the situation. A failed check is never retried.
for _ in range(4):
    if (code := main()) is not None:
        sys.exit(code)
sys.exit("the provider was never slow in four set-ups")
