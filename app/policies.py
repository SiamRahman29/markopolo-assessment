"""Versioned brand policies.

A version has two parts: `body` is the text customers may be quoted, `rules` is what code enforces.
A rule that is missing means "the policy does not say", and those requests always go to a human.
"""
import json
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Status = Literal["placed", "packed", "shipped"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Localized(Strict):
    en: str
    bn: str
    banglish: str


class CancelRule(Strict):
    allowed_statuses: list[Status]
    cod_only: bool = False


class AddressRule(Strict):
    allowed_statuses: list[Status]


class ReturnsRule(Strict):
    accepted: bool = True
    window_days: int = Field(default=0, ge=0)
    sale_window_days: int | None = None
    condition: Localized | None = None    # the customer must confirm this before an automatic refund


class SaleRule(Strict):
    item_contains: str
    ordered_from: date
    ordered_to: date


class DamagedRule(Strict):
    reasons: list[Literal["damaged", "expired"]]
    window_hours: int | None = None
    photo_required: bool = False


class Rules(Strict):
    cancel: CancelRule | None = None
    address_change: AddressRule | None = None
    returns: ReturnsRule | None = None
    sale: list[SaleRule] = []
    damaged: DamagedRule | None = None
    delivery_note: Localized | None = None
    never_state: list[str] = []           # regexes that may never appear in a generated answer


class PolicyIn(Strict):
    tenant: str
    effective_from: AwareDatetime
    body: str = Field(min_length=20, max_length=8000)
    rules: Rules


async def add_version(c, p: PolicyIn, actor: str) -> int:
    await c.execute("SELECT pg_advisory_xact_lock(7002, hashtext(%s))", (p.tenant,))
    row = await (await c.execute(
        """INSERT INTO policies (tenant, version, effective_from, body, rules, created_by)
           SELECT %s, coalesce(max(version), 0) + 1, %s, %s, %s, %s FROM policies WHERE tenant = %s
           RETURNING version""",
        (p.tenant, p.effective_from, p.body, Jsonb(p.rules.model_dump(mode="json")), actor, p.tenant),
    )).fetchone()
    await c.execute(
        """INSERT INTO audit_log (tenant, actor, action, policy_version, inputs)
           VALUES (%s, %s, 'policy.added', %s, %s)""",
        (p.tenant, actor, row["version"], Jsonb({"effective_from": p.effective_from})))
    return row["version"]


async def policy_at(c, tenant: str, at: datetime) -> dict:
    """The version in force when the customer sent the message."""
    row = await (await c.execute(
        """SELECT version, body, rules FROM policies WHERE tenant = %s AND effective_from <= %s
           ORDER BY effective_from DESC, version DESC LIMIT 1""", (tenant, at))).fetchone()
    if row is None:   # before the first version: nothing is allowed automatically
        return {"version": 0, "body": "", "rules": Rules()}
    return {**row, "rules": Rules.model_validate(row["rules"])}


async def seed(c, directory="seed/policies"):
    await c.execute("SELECT pg_advisory_xact_lock(7003)")
    if (await (await c.execute("SELECT 1 FROM policies LIMIT 1")).fetchone()) is None:
        for f in sorted(Path(directory).glob("*.json")):
            await add_version(c, PolicyIn.model_validate(json.loads(f.read_text())), "seed")
