"""Do the tests notice when a safeguard is removed? Each entry breaks one safeguard in a temporary copy of the
project and runs the tests there. A change that no test notices is a hole in the tests and fails this script."""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
BREAKS = [   # (safeguard, file, original text, replacement)
    ("customers see only their own rows", "app/schema.sql",
     "USING (tenant = current_setting('app.tenant', true) AND phone = current_setting('app.phone', true))", "USING (true)"),
    ("staff see only their brands", "app/schema.sql",
     "USING (tenant = ANY (string_to_array(current_setting('app.tenants', true), ',')))", "USING (true)"),
    ("large refunds need a person", "app/config.py", "AUTO_REFUND_LIMIT_BDT = 2000", "AUTO_REFUND_LIMIT_BDT = 10**9"),
    ("several small refunds need a person", "app/engine.py", "elif already + order", "elif False and already + order"),
    ("no guess when a foreign number is typed", "app/engine.py", "elif changes_something and unexplained_numbers(", "elif False and unexplained_numbers("),
    ("the model must agree with the typed number", "app/engine.py", "if order and changes_something and not ctx.degraded and typed[0]", "if False and typed[0]"),
    ("only a polite word may follow a request", "app/text.py", "return all(word in _POLITE", "return True or all(word in _POLITE"),
    ("a wrong seq does not block for ever", "app/service.py", "- interval '10 minutes'", "- interval '100 years'"),
    ("a request cannot be older than its order", "app/engine.py", "timedelta(0) <= age < limit", "age < limit"),
    ("policy windows need the right unit", "app/policies.py", "if missing := used - {None} - windows(self.body, unit):", "if missing := {str(x) for x in used - {None}} - in_body:"),
    ("'do not cancel' is not a cancellation", "app/engine.py", "\"refund\") and negated(ctx.text):", "\"refund\") and False:"),
    ("late messages change nothing", "app/engine.py", "    if ctx.superseded:\n        return", "    if False:\n        return"),
    ("no changes without a model", "app/engine.py", "    if ctx.degraded:\n        return handover(f\"{u.intent}", "    if False:\n        return handover(f\"{u.intent}"),
    ("addresses must be complete", "app/engine.py", "if not _complete_address(address, ctx):", "if not address:"),
    ("other people's data is refused", "app/engine.py", "    if u.about_other_people:", "    if False:"),
    ("a photo is needed where the policy says so", "app/main.py", "if r and r[\"photo_required\"] and not", "if False and not"),
    ("ask the provider before paying", "app/refunds.py", "        if rows:\n", "        if False:\n"),
    ("the payment key never changes", "app/refunds.py", "f\"refund:{r['tenant']}:{r['order_id']}\"", "f\"refund:{r['id']}:{r['attempts']}\""),
    ("only one approver wins", "app/main.py", "WHERE id = %s AND status = %s AND jsonb", "WHERE id = %s AND %s <> '' AND jsonb"),
    ("a reused event id is refused", "app/service.py", "if row[\"body_hash\"] != h:", "if False:"),
    ("the policy in force on the day applies", "app/policies.py", "AND effective_from <= %s\n", "AND %s IS NOT NULL\n"),
    ("policy wording is checked", "app/policies.py", "numbers(value) for lang", "set() for lang"),
    ("only one worker takes a refund", "app/refunds.py", "AND (lease_until IS NULL OR lease_until < now())", ""),
    ("the customer must say the return condition", "app/engine.py", "if rules.returns.condition and not _confirmed(", "if False and not _confirmed("),
    ("\"I wore it\" outweighs a confirmation", "app/text.py", "if any(_SPOILED.search(t) for t in rest):", "if False:"),
    ("\"yes\" counts only after our question", "app/engine.py", "if plain_yes(ctx.text) and ctx.last_reply in questions:", "if plain_yes(ctx.text):"),
    ("the approver has seen a withdrawal", "app/main.py", "AND jsonb_array_length(withdrawals) <= %s", "AND %s >= 0"),
    ("a withdrawal is noticed without the model", "app/engine.py", "u.intent not in (\"order_status\", \"policy_question\") and negated(ctx.text))", "False)"),
    ("a cancelled order is never called unchanged", "app/engine.py", "    if order[\"status\"] == \"cancelled\":\n        return person(", "    if False:\n        return person("),
    ("a message can add a withdrawal, nothing else", "app/schema.sql", "GRANT UPDATE (withdrawals, updated_at) ON refunds", "GRANT UPDATE ON refunds"),
]


def attempt(i_break):
    i, (name, file, old, new) = i_break
    with tempfile.TemporaryDirectory(prefix="sabotage-") as tmp:
        copy = Path(tmp) / "p"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", ".env", ".hypothesis"))
        target = copy / file
        text = target.read_text()
        assert text.count(old) == 1, f"{name}: the text to break must occur once in {file}"
        target.write_text(text.replace(old, new))
        server = os.environ.get("TEST_PG", "postgresql://postgres:postgres@localhost:55432")
        env = {**os.environ, "PYTEST_DATABASE_URL": f"{server}/sabotage{i}_eval", "EVAL_SHARDS": "2",
               "EVAL_DATABASE_URL": f"{server}/sabotage{i}_{{shard}}_eval"}
        for by, cmd in (("tests", ["-m", "pytest", "-q", "-x"]), ("evaluation", ["-m", "evals.run", "scripted"])):
            if subprocess.run([sys.executable, *cmd], cwd=copy, env=env, capture_output=True, timeout=300).returncode:
                return name, by
    return name, None


def main():
    chosen = [b for b in BREAKS if not sys.argv[1:] or any(w in b[0] for w in sys.argv[1:])]   # words pick a subset
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "4"))) as pool:
        results = list(pool.map(attempt, enumerate(chosen)))
    missed = [n for n, by in results if by is None]
    lines = ["# Sabotage test", "", "Each row removes one safeguard from a copy of the code (`python scripts/sabotage.py`).",
             "", f"Noticed: **{len(results) - len(missed)} of {len(results)}**", "", "| Safeguard removed | Noticed by |", "|---|---|",
             *(f"| {n} | {by or '**nothing**'} |" for n, by in results)]
    if chosen == BREAKS:
        (ROOT / "reports" / "sabotage.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
