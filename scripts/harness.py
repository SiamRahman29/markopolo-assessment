"""Starts a private copy of the whole system (service, payment provider, fake model) for one test."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx2
import psycopg

ROOT = Path(__file__).parent.parent
SERVER = os.environ.get("TEST_PG", "postgresql://postgres:postgres@localhost:55432")
STAFF = {"t-rina": {"name": "rina", "tenants": ["aurora", "bytekart", "greenleaf"]},
         "t-sami": {"name": "sami", "tenants": ["aurora", "bytekart", "greenleaf"]}}


class System:
    def __init__(self, name: str, port: int, model_delay="1.5", fail_rate="0"):
        self.db_url, self.url = f"{SERVER}/{name}_test", f"http://127.0.0.1:{port}"
        self.pay_url = f"http://127.0.0.1:{port + 1}"
        self.port, self.procs = port, []
        for p in range(port, port + 3):     # a process left over from another run would falsify this one
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", p)) == 0:
                    raise RuntimeError(f"port {p} is in use; stop the process that holds it")
        with psycopg.connect(f"{SERVER}/postgres", autocommit=True) as c:
            c.execute(f'DROP DATABASE IF EXISTS "{name}_test" WITH (FORCE)')
            c.execute(f'CREATE DATABASE "{name}_test"')
        self._spawn([sys.executable, "data/mock_payments.py"], PORT=str(port + 1))
        self._spawn([sys.executable, "scripts/fake_anthropic.py"], PORT=str(port + 2), DELAY_S=model_delay,
                    FAIL_RATE=fail_rate)
        try:
            self.start()
            if self.provider_refunds():
                raise RuntimeError("the payment provider did not start empty")
        except BaseException:
            self.stop()
            raise

    def _spawn(self, cmd, **env):
        p = subprocess.Popen(cmd, cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def launch(self, port):
        return self._spawn(
            [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app", "--port", str(port)],
            DATABASE_URL=self.db_url, PAYMENTS_URL=self.pay_url, STAFF_TOKENS=json.dumps(STAFF), WEBHOOK_TOKEN="",
            ANTHROPIC_BASE_URL=f"http://127.0.0.1:{self.port + 2}", ANTHROPIC_API_KEY="fake", CEREBRAS_API_KEY="")

    def start_copy(self, port):
        process = self.launch(port)
        for _ in range(150):
            try:
                if httpx2.get(f"http://127.0.0.1:{port}/readyz", timeout=1).status_code == 200:
                    return process
            except httpx2.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("service did not start")

    def start(self):
        self.app = self.start_copy(self.port)

    def kill(self):
        self.app.kill()      # SIGKILL: no clean-up code runs
        self.app.wait()

    def stop(self):
        for p in self.procs:
            p.kill()
        for p in self.procs:
            p.wait()

    def sql(self, q, *args):
        with psycopg.connect(self.db_url, row_factory=psycopg.rows.dict_row) as c:
            return c.execute(q, args).fetchall()

    def provider_refunds(self):
        return httpx2.get(self.pay_url + "/refunds", timeout=5).json()["refunds"]


def event(eid, order, text, seq=1):
    return {"event_id": eid, "tenant": order["tenant"], "from": order["phone"], "seq": seq,
            "sent_at": "2026-12-21T12:00:00+06:00", "text": text}


def report(name, title, checks: list[tuple[str, bool]], facts: list[tuple[str, object]]) -> int:
    ok = all(c[1] for c in checks)
    lines = [f"# {title}", "", f"Run {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} with `python scripts/{name}.py`. "
             "The model is a local stand-in; the payment provider is the unmodified `mock_payments.py`.",
             "", f"Result: **{'pass' if ok else 'FAIL'}**", "", "| Check | Result |", "|---|---|",
             *(f"| {t} | {'pass' if good else 'FAIL'} |" for t, good in checks), "", "| Measured | Value |", "|---|---|",
             *(f"| {k} | {v} |" for k, v in facts)]
    (ROOT / "reports" / f"{name}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if ok else 1
