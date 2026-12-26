"""Integration tests against a real Postgres: isolation, approvals, policies, refund worker."""
import asyncio
import os
import uuid

import httpx2
import psycopg
import pytest

from app.cleaning import clean, parse_date
from app.config import Settings
from app.main import create_app
from app.model import CerebrasModel, Chain, ModelUnavailable, Provider, Understanding
from app.refunds import RefundWorker
from app.text import condition_stated, normalize_phone, only_polite, order_refs
from evals.run import ensure_database

DSN = os.environ.get("PYTEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:55432/support_pytest_eval")
STAFF = {"all": {"name": "rina", "tenants": ["aurora", "bytekart", "greenleaf"]},
         "one": {"name": "karim", "tenants": ["bytekart"]}}
A1 = "+8801711000001"


class Model:
    result = None

    async def understand(self, payload):
        if self.result is None:
            raise ModelUnavailable("down")
        return Understanding(**self.result), {"model": "test"}


def run(test):
    """Run an async test with a fresh database and an in-process client."""
    async def go():
        ensure_database(DSN)
        app = create_app(Settings(database_url=DSN, staff_tokens=STAFF, webhook_token="", gap_wait_s=0.1),
                         model=Model(), background=False)
        async with app.router.lifespan_context(app):
            async with app.state.db.system() as c:
                await c.execute("TRUNCATE events, refunds, handovers, outbound, audit_log, orders, policies CASCADE")
            await app.state.service.bootstrap()
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://t") as client:
                await test(app, client)
    asyncio.run(go())


def ev(text="hi", tenant="aurora", phone=A1, seq=1, at="2026-12-21T10:00:00+06:00", eid=None):
    return {"event_id": eid or uuid.uuid4().hex, "tenant": tenant, "from": phone, "seq": seq, "sent_at": at, "text": text}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def pending_refund(app, client):
    app.state.service.model.result = dict(language="en", intent="refund", order_id="ORD-2001", refund_reason="damaged")
    r = (await client.post("/webhook", json=ev("refund ORD-2001, it is torn"))).json()
    return r["action"]["refund_id"]


# --- cleaning ---

@pytest.mark.parametrize("raw", ["+8801716252221", "8801716252221", "01716252221", "01716-252221", "০১৭১৬২৫২২২১"])
def test_phone_spellings(raw):
    assert normalize_phone(raw) == "+8801716252221"


def test_cleaning_counts():
    orders, rep = clean("data/orders.csv")
    assert (rep["rows_read"], len(orders), len(rep["rejected"]), len(rep["undecided"])) == (185, 184, 1, 28)
    by = {(o["tenant"], o["order_id"]): o for o in orders}
    assert by["aurora", "ORD-1005"]["total_bdt"] is None
    assert by["bytekart", "ORD-1010"]["order_date"] is None
    assert parse_date("31/11/2026") == (None, "date_invalid")


def test_house_number_is_not_an_order():
    assert order_refs("House 1005, Road 2", {"ORD-1007"}) == []
    assert order_refs("ord ২০০১ and 1007", {"ORD-1007"}) == ["ORD-2001", "ORD-1007"]


@pytest.mark.parametrize("text,polite", [("Thank you!", True), ("taratari koren please", True), ("ধন্যবাদ।", True), ("??", True),
                                         ("no", False), ("please don't", False), ("ok wait", False), ("koren na", False), ("থাক", False)])
def test_only_polite(text, polite):
    assert only_polite(text) is polite


TAGS, SEALED = "unworn and still has its tags", "still in its sealed box"


@pytest.mark.parametrize("condition,said,stated", [
    (TAGS, ["It is unworn with all tags on."], True),
    (TAGS, ["I don't like it any more. Never worn, tags attached."], True),
    (TAGS, ["I changed my mind", "yes, unworn and the tags are still on"], True),
    (TAGS, ["kurti ta pori nai, tag shoho ache"], True),
    (TAGS, ["কুর্তিটা অব্যবহৃত, ট্যাগ আছে"], True),
    (TAGS, ["কুর্তিটা পরিনি, ট্যাগসহ আছে"], True),
    (SEALED, ["still in sealed box, changed my mind"], True),
    (SEALED, ["box ta khuli nai"], True),
    (SEALED, ["বক্স সিল করা আছে"], True),
    (TAGS, ["changed my mind, refund me"], False),
    (TAGS, ["It is unworn."], False),                                    # the tags were not mentioned
    (TAGS, ["I wore it twice and cut the tags off, refund me"], False),
    (TAGS, ["Unworn with tags. Well, I wore it once."], False),
    (TAGS, ["I wore it once", "unworn with tags"], False),               # an earlier message counts too
    (TAGS, ["It is not unworn, but it has tags on"], False),
    (TAGS, ["If it is unworn with tags on, can I return it"], False),
    (TAGS, ["Does it have to be unworn with tags on?"], False),
    (TAGS, ["unworn but the tags are not on"], False),
    (TAGS, ["ekbar porechi, tag ache"], False),
    (TAGS, ["unworn kintu tag nai"], False),
    (TAGS, ["একবার পরেছি, ট্যাগ আছে"], False),
    (TAGS, ["অব্যবহৃত, কিন্তু ট্যাগ নেই"], False),
    (SEALED, ["sealed box, but I opened it"], False),
    (SEALED, ["box is not sealed"], False),
    (SEALED, ["box khule felechi, sealed box chilo"], False),
    ("in its original wrapping", ["it is in its original wrapping"], False),     # no check exists, so a person decides
])
def test_condition_needs_the_customers_own_words(condition, said, stated):
    assert condition_stated(condition, said) is stated


def test_a_plain_yes_counts_only_after_our_question():
    async def t(app, client):
        async def send(text, seq, **form):
            app.state.service.model.result = dict(language="en", intent="refund", order_id="ORD-2002",
                                                  refund_reason="changed_mind", **form)
            r = await client.post("/webhook", json=ev(text, phone="01711000002", seq=seq))
            return r.json()["action"]["status"]
        assert await send("ORD-2002, I changed my mind", 1) == "needs_info"
        assert await send("Yes, thanks", 2, condition_confirmed=True) == "queued"
    run(t)


def test_a_yes_to_nothing_confirms_nothing():
    async def t(app, client):
        app.state.service.model.result = dict(language="en", intent="refund", order_id="ORD-2002",
                                              refund_reason="changed_mind", condition_confirmed=True)
        r = await client.post("/webhook", json=ev("yes", phone="01711000002"))
        assert r.json()["action"]["status"] == "pending_approval"
    run(t)


def test_a_plain_yes_does_not_undo_what_the_customer_said_before():
    async def t(app, client):
        async def send(text, seq, **form):
            app.state.service.model.result = dict(language="en", intent="refund", order_id="ORD-2002",
                                                  refund_reason="changed_mind", **form)
            r = await client.post("/webhook", json=ev(text, phone="01711000002", seq=seq))
            return r.json()["action"]["status"]
        assert await send("ORD-2002, I wore it twice and changed my mind", 1) == "needs_info"
        assert await send("yes", 2, condition_confirmed=True) == "pending_approval"
    run(t)


# --- isolation in the database itself ---

def test_row_level_security():
    async def t(app, client):
        async with app.state.db.customer("aurora", A1) as c:
            rows = await (await c.execute("SELECT tenant, order_id FROM orders")).fetchall()
            assert rows == [{"tenant": "aurora", "order_id": "ORD-2001"}]
            cur = await c.execute("UPDATE orders SET status = 'cancelled' WHERE order_id = 'ORD-1006'")
            assert cur.rowcount == 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            async with app.state.db.customer("aurora", A1) as c:
                await c.execute("UPDATE refunds SET status = 'approved'")
        async with app.state.db.staff(["bytekart"]) as c:
            assert (await (await c.execute("SELECT DISTINCT tenant FROM orders")).fetchall()) == [{"tenant": "bytekart"}]
    run(t)


def test_audit_is_append_only():
    async def t(app, client):
        await client.post("/webhook", json=ev("human please"))
        with pytest.raises(psycopg.errors.RaiseException):
            async with app.state.db.system() as c:
                await c.execute("DELETE FROM audit_log")
    run(t)


# --- webhook ---

def test_bad_input_and_reused_id():
    async def t(app, client):
        assert (await client.post("/webhook", json=ev(tenant="other"))).status_code == 422
        assert (await client.post("/webhook", json=ev(phone="12345"))).status_code == 422
        assert (await client.post("/webhook", json=ev("x" * 200_000))).status_code == 413
        assert (await client.post("/webhook", json=ev("a", eid="x"))).status_code == 200
        assert (await client.post("/webhook", json=ev("b", eid="x"))).status_code == 409
    run(t)


def test_tool_failure_is_safe_and_retryable(monkeypatch):
    async def t(app, client):
        e, svc = ev("human please"), app.state.service
        original = svc._apply
        async def broken(*a):
            raise RuntimeError("disk full")
        monkeypatch.setattr(svc, "_apply", broken)
        r = await client.post("/webhook", json=e)
        assert r.status_code == 503 and "do not assume" in r.json()["reply"]
        monkeypatch.setattr(svc, "_apply", original)
        r = await client.post("/webhook", json=e)
        assert r.status_code == 200 and r.json()["action"]["type"] == "handover"
    run(t)


# --- approvals ---

def test_approval_rules():
    async def t(app, client):
        url = f"/api/refunds/{await pending_refund(app, client)}/approve"
        assert (await client.post(url, json={})).status_code == 401
        assert (await client.post(url, json={"photo_checked": True}, headers=auth("one"))).status_code == 404
        assert (await client.post(url, json={}, headers=auth("all"))).status_code == 422
        two = await asyncio.gather(*(client.post(url, json={"photo_checked": True}, headers=auth("all")) for _ in range(2)))
        assert sorted(r.status_code for r in two) == [200, 409]
        log = (await client.get("/api/audit?order_id=ORD-2001", headers=auth("all"))).json()
        assert [x["actor"] for x in log] == ["staff:rina", "policy-engine"] and log[1]["policy_version"] == 2
    run(t)


async def say(app, client, text, seq, tenant="aurora", phone=A1, **form):
    app.state.service.model.result = dict(language="en", **form) if form else None
    return (await client.post("/webhook", json=ev(text, tenant, phone, seq=seq))).json()


def test_approver_must_see_a_withdrawal_before_approving():
    async def t(app, client):
        rid = await pending_refund(app, client)
        url = f"/api/refunds/{rid}/approve"
        async def card():
            return (await client.get("/api/refunds", headers=auth("all"))).json()[0]
        assert (await card())["withdrawals"] == []                      # the approver opens the page now
        r = await say(app, client, "Please don't refund ORD-2001, I will keep the saree", 2, intent="withdraw", order_id="ORD-2001")
        assert r["action"]["type"] == "withdraw" and r["action"]["status"] == "pending_approval"
        assert "Nothing has been changed" not in r["reply"]
        late = await client.post(url, json={"photo_checked": True}, headers=auth("all"))
        assert late.status_code == 409 and "withdraw" in late.json()["detail"]
        now = await card()
        assert [w["text"] for w in now["withdrawals"]] == ["Please don't refund ORD-2001, I will keep the saree"]
        assert [m["text"] for m in now["later_messages"]] == ["Please don't refund ORD-2001, I will keep the saree"]
        ok = await client.post(url, json={"photo_checked": True, "withdrawals_seen": 1}, headers=auth("all"))
        assert ok.status_code == 200
    run(t)


def test_rejecting_a_withdrawn_refund_tells_the_customer_it_is_closed():
    async def t(app, client):
        rid = await pending_refund(app, client)
        await say(app, client, "no refund needed, I will keep it", 2, intent="withdraw", order_id="ORD-2001")
        r = await client.post(f"/api/refunds/{rid}/reject", json={}, headers=auth("all"))
        assert r.status_code == 200
        sent = (await client.get("/api/outbound", headers=auth("all"))).json()
        assert "closed" in sent[0]["body"] and "could not approve" not in sent[0]["body"]
    run(t)


def test_withdrawal_is_flagged_without_a_model_too():
    async def t(app, client):
        await pending_refund(app, client)
        r = await say(app, client, "Please don't refund ORD-2001", 2)     # no form: the model is down
        assert r["understood_by"] == "rules" and r["action"]["status"] == "pending_approval"
        card = (await client.get("/api/refunds", headers=auth("all"))).json()[0]
        assert len(card["withdrawals"]) == 1
    run(t)


def test_withdrawal_after_approval_goes_to_a_person():
    async def t(app, client):
        rid = await pending_refund(app, client)
        await client.post(f"/api/refunds/{rid}/approve", json={"photo_checked": True}, headers=auth("all"))
        r = await say(app, client, "don't refund ORD-2001 please", 2, intent="withdraw", order_id="ORD-2001")
        assert r["action"]["handover"] and "already approved" in r["reply"]
        assert "Nothing has been" not in r["reply"]
    run(t)


def test_a_later_message_is_shown_even_if_nobody_understood_it():
    async def t(app, client):
        await pending_refund(app, client)
        await say(app, client, "hmm the saree looks fine after all", 2, intent="other")
        card = (await client.get("/api/refunds", headers=auth("all"))).json()[0]
        assert [m["text"] for m in card["later_messages"]] == ["hmm the saree looks fine after all"] and card["withdrawals"] == []
    run(t)


def test_customer_role_can_only_add_a_withdrawal():
    async def t(app, client):
        await pending_refund(app, client)
        for change in ("status = 'approved'", "amount_bdt = 1", "decided_by = 'staff:x'"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                async with app.state.db.customer("aurora", A1) as c:
                    await c.execute(f"UPDATE refunds SET {change}")
    run(t)


def test_small_refunds_cannot_add_up_past_the_limit():
    async def t(app, client):
        async with app.state.db.system() as c:
            await c.execute("""INSERT INTO orders (tenant, order_id, phone, item, qty, total_bdt, order_date, status, payment)
                               VALUES ('aurora', 'ORD-3001', '+8801711000002', 'Scarf', 1, 551, '2026-12-19', 'delivered', 'card'),
                                      ('aurora', 'ORD-3002', '+8801711000002', 'Belt', 1, 550, '2026-12-19', 'delivered', 'card')""")
        got = []
        for seq, order in enumerate(("ORD-2002", "ORD-3001", "ORD-3002"), 1):     # 1,450 then 551 (2,001) then 550 (2,000)
            app.state.service.model.result = dict(language="en", intent="refund", order_id=order,
                                                  refund_reason="changed_mind", condition_confirmed=True)
            r = await client.post("/webhook", json=ev(f"refund {order}, unworn with tags", phone="01711000002", seq=seq))
            got.append(r.json()["action"]["status"])
        assert got == ["queued", "pending_approval", "queued"]
    run(t)


def test_policy_takes_effect_by_date_without_restart():
    async def t(app, client):
        rules = {"cancel": {"allowed_statuses": ["placed"]}}
        body = {"tenant": "aurora", "effective_from": "2026-12-22T00:00:00+06:00", "body": "- Orders can be cancelled until packed.", "rules": rules}
        assert (await client.post("/api/policies", json=body, headers=auth("one"))).status_code == 403
        r = await client.post("/api/policies", json=body, headers=auth("all"))
        assert r.json() == {"tenant": "aurora", "version": 3, "backdated": r.json()["backdated"]}
        app.state.service.model.result = dict(language="en", intent="cancel", order_id="ORD-1006")
        got = []
        for seq, day in ((1, 21), (2, 23)):
            r = (await client.post("/webhook", json=ev("cancel ORD-1006", phone="01716480894", seq=seq,
                                                       at=f"2026-12-{day}T10:00:00+06:00"))).json()
            got.append((r["policy_version"], r["action"]["type"]))
        assert got == [(2, "handover"), (3, "cancel")]
    run(t)


def test_a_huge_seq_does_not_block_a_customer_for_ever():
    async def t(app, client):
        app.state.service.model.result = dict(language="en", intent="cancel", order_id="ORD-2003")
        async def send(text, seq, at):
            r = await client.post("/webhook", json=ev(text, "greenleaf", seq=seq, at=f"2026-12-21T{at}:00+06:00"))
            return r.json()["action"]["status"]
        await send("is anyone there", 2**31 - 1, "10:00")
        assert await send("cancel ORD-2003", 2, "10:05") == "refused"      # may be a real late message
        assert await send("cancel ORD-2003", 3, "10:30") == "done"
    run(t)


def test_a_refund_dated_before_its_order_needs_a_person():
    async def t(app, client):
        app.state.service.model.result = dict(language="en", intent="refund", order_id="ORD-2002", refund_reason="changed_mind",
                                              condition_confirmed=True)
        r = await client.post("/webhook", json=ev("refund ORD-2002, unworn with tags", phone="01711000002",
                                                  at="2026-11-20T10:00:00+06:00"))
        assert r.json()["action"]["status"] == "pending_approval"
    run(t)


def test_policy_upload_rejects_mistakes():
    async def t(app, client):
        text = {"en": "Return within 14 days.", "bn": "১৪ দিনের মধ্যে ফেরত দিন।", "banglish": "14 din er moddhe ferot din."}
        good = {"tenant": "aurora", "effective_from": "2027-01-01T00:00:00+06:00", "body": "- Returns within 14 days of delivery.",
                "rules": {"returns": {"window_days": 14}, "answers": {"returns": text}}}
        def post(rules=None, **change):
            return client.post("/api/policies", json={**good, "rules": {**good["rules"], **(rules or {})}, **change}, headers=auth("all"))
        assert (await post()).status_code == 201
        assert (await post(rules={"returns": {"window_days": 41}})).status_code == 422
        assert (await post(rules={"answers": {"returns": {**text, "en": "Return within 41 days."}}})).status_code == 422
        assert (await post(rules={"answers": {"returns": {**text, "bn": "ফেরত দিন।"}}})).status_code == 422
        assert (await post(rules={"refund_everything": True})).status_code == 422
        # "5-7 working days" does not make a 7-day return window right.
        assert (await post(body="- Returns within 3 days. Refunds take 5-7 working days.",
                           rules={"returns": {"window_days": 7}, "answers": {}})).status_code == 422
    run(t)


def test_poison_message_reaches_a_person(monkeypatch):
    """A message that fails every time must not retry for ever or disappear."""
    async def t(app, client):
        svc = app.state.service
        original = svc._understand
        async def broken(e, attempt):
            if attempt <= 5:
                raise RuntimeError("poison")
            return await original(e, attempt)
        monkeypatch.setattr(svc, "_understand", broken)
        assert (await client.post("/webhook", json=ev("where is my order", eid="p"))).status_code == 503
        for _ in range(5):
            async with app.state.db.system() as c:
                await c.execute("UPDATE events SET lease_until = now() - interval '1 second'")
            try:
                await svc.recover_one()
            except RuntimeError:
                pass
        async with app.state.db.system() as c:
            assert (await (await c.execute("SELECT status FROM events")).fetchone())["status"] == "done"
            assert await (await c.execute("SELECT 1 FROM handovers")).fetchone()
            assert await (await c.execute("SELECT 1 FROM outbound WHERE dedupe_key = 'event:p'")).fetchone()
    run(t)


# --- model providers ---

class Broken(Provider):
    calls = 0

    async def _call(self, payload):
        self.calls += 1
        await asyncio.sleep(9)


def backup(answer, status=200):
    m = CerebrasModel("qwen-3.8-27b", 1, "http://b", "k")
    m._http = httpx2.AsyncClient(base_url="http://b", transport=httpx2.MockTransport(lambda r: httpx2.Response(status, json=answer)))
    return m


def reply(content, stop="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": stop}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}


def test_second_provider_takes_over_and_breaker_opens():
    async def go():
        first = Broken("main", 0.02)
        form = Understanding(language="en", intent="human").model_dump_json()
        chain = Chain(first, backup(reply(form)))
        for _ in range(8):
            u, usage = await chain.understand({"new_message": "x"})
            assert u.intent == "human" and usage["model"] == "qwen-3.8-27b" and usage["cost_usd"] > 0
        assert first.calls == 5       # then the breaker stops wasting the customer's time
    asyncio.run(go())


@pytest.mark.parametrize("answer,status", [({}, 500), ({}, 429), ({"choices": []}, 200), (reply("not json"), 200),
                                           (reply('{"language":"en","intent":"transfer_money"}'), 200), (reply("{", "length"), 200)])
def test_unusable_model_answers_are_refused(answer, status):
    async def go():
        with pytest.raises(ModelUnavailable):
            await Chain(Broken("main", 0.01), backup(answer, status)).understand({"new_message": "x"})
    asyncio.run(go())


# --- refund worker against a provider that misbehaves on cue ---

def worker_case(post, lookup, expect, posts):
    async def t(app, client):
        rid = await pending_refund(app, client)
        await client.post(f"/api/refunds/{rid}/approve", json={"photo_checked": True}, headers=auth("all"))
        sent, moved = [], []
        def provider(req):
            if req.method == "GET":
                return lookup(moved)
            sent.append(req.headers["Idempotency-Key"])
            return post(moved)
        w = RefundWorker(app.state.service.s, app.state.db,
                         httpx2.AsyncClient(transport=httpx2.MockTransport(provider), base_url="http://p"))
        for _ in range(2):
            async with app.state.db.system() as c:
                await c.execute("UPDATE refunds SET next_attempt_at = now()")
            await w.run_one()
        async with app.state.db.system() as c:
            row = await (await c.execute("SELECT status FROM refunds")).fetchone()
        assert row["status"] == expect and len(sent) == posts and len(set(sent)) <= 1
    run(t)


REC = {"tenant": "aurora", "order_id": "ORD-2001", "amount_bdt": 6800, "refund_id": "r1"}


def found(moved):
    return httpx2.Response(200, json={"refunds": moved})


def test_timeout_after_money_moved_is_not_sent_again():
    def post(moved):
        moved.append(REC)
        raise httpx2.ReadTimeout("late")
    worker_case(post, found, "succeeded", posts=1)


@pytest.mark.parametrize("point", ["before_lookup", "before_send", "after_money_moved", "before_commit"])
def test_crash_at_every_step_pays_exactly_once(point, monkeypatch):
    """A dying process is a BaseException nobody handles; a second worker then finds only what was committed."""
    class Killed(BaseException):
        pass

    async def t(app, client):
        rid = await pending_refund(app, client)
        await client.post(f"/api/refunds/{rid}/approve", json={"photo_checked": True}, headers=auth("all"))
        moved, armed = [], [True]

        def die(at):
            if armed[0] and at == point:
                armed[0] = False
                raise Killed

        def provider(req):
            if req.method == "GET":
                die("before_lookup")
                return found(moved)
            die("before_send")
            moved.append(REC)
            die("after_money_moved")
            return httpx2.Response(200, json=REC)

        def worker():
            return RefundWorker(app.state.service.s, app.state.db, httpx2.AsyncClient(
                transport=httpx2.MockTransport(provider), base_url="http://p"))
        first = worker()
        finish = first._finish
        async def dying_finish(*a):
            die("before_commit")
            await finish(*a)
        first._finish = dying_finish
        with pytest.raises(Killed):
            await first.run_one()
        assert not await worker().run_one()          # the lease still protects the attempt
        async with app.state.db.system() as c:
            await c.execute("UPDATE refunds SET lease_until = now() - interval '1 second'")
        assert await worker().run_one()
        async with app.state.db.system() as c:
            r = await (await c.execute("SELECT status FROM refunds")).fetchone()
            told = await (await c.execute("SELECT count(*) n FROM outbound")).fetchone()
        assert (r["status"], len(moved), told["n"]) == ("succeeded", 1, 1)
    run(t)


def test_second_worker_sending_during_a_slow_attempt_pays_once():
    """The December incident: the first request is still running, so a look-up finds nothing and both workers send."""
    async def t(app, client):
        rid = await pending_refund(app, client)
        await client.post(f"/api/refunds/{rid}/approve", json={"photo_checked": True}, headers=auth("all"))
        paid, sent = {}, []
        first_is_sending, let_first_finish = asyncio.Event(), asyncio.Event()

        async def provider(req):
            if req.method == "GET":
                return found([])
            sent.append(req.headers["Idempotency-Key"])
            paid[sent[-1]] = REC                      # the provider pays once per key
            if len(sent) == 1:
                first_is_sending.set()
                await let_first_finish.wait()
            return httpx2.Response(200, json=REC)

        def worker():
            return RefundWorker(app.state.service.s, app.state.db, httpx2.AsyncClient(
                transport=httpx2.MockTransport(provider), base_url="http://p"))
        slow = asyncio.create_task(worker().run_one())
        await asyncio.wait_for(first_is_sending.wait(), 10)
        async with app.state.db.system() as c:
            await c.execute("UPDATE refunds SET lease_until = now() - interval '1 second'")
        assert await worker().run_one()
        let_first_finish.set()
        await slow
        async with app.state.db.system() as c:
            r = await (await c.execute("SELECT status FROM refunds")).fetchone()
            told = await (await c.execute("SELECT count(*) n FROM outbound")).fetchone()
        assert (r["status"], len(sent), len(paid), told["n"]) == ("succeeded", 2, 1, 1)
    run(t)


def test_failure_is_retried_with_the_same_key():
    worker_case(lambda moved: httpx2.Response(500, json={}), found, "approved", posts=2)


def test_nothing_sent_when_lookup_fails():
    worker_case(lambda moved: httpx2.Response(200, json=REC), lambda moved: httpx2.Response(503), "approved", posts=0)


def test_different_amount_at_provider_goes_to_a_person():
    worker_case(lambda moved: httpx2.Response(200, json=REC),
                lambda moved: httpx2.Response(200, json={"refunds": [{**REC, "amount_bdt": 1}]}), "needs_attention", posts=0)
