"""All settings come from the environment so the same image runs everywhere."""
import json
import os
from dataclasses import dataclass, field

TENANTS = {"aurora": "Aurora", "bytekart": "ByteKart", "greenleaf": "GreenLeaf"}

# Also enforced by a CHECK constraint on the refunds table (schema.sql).
AUTO_REFUND_LIMIT_BDT = 2000


def _staff() -> dict:
    """STAFF_TOKENS={"<token>": {"name": "rina", "tenants": ["aurora"]}}"""
    return json.loads(os.environ.get("STAFF_TOKENS") or "{}")


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get(
        "DATABASE_URL", "postgresql://postgres:postgres@localhost:55432/support"))
    payments_url: str = field(default_factory=lambda: os.environ.get("PAYMENTS_URL", "http://localhost:9000"))
    orders_csv: str = field(default_factory=lambda: os.environ.get("ORDERS_CSV", "data/orders.csv"))
    model: str = field(default_factory=lambda: os.environ.get("MODEL", "claude-haiku-5-5"))
    staff_tokens: dict = field(default_factory=_staff)
    # Optional shared secret. When set, the channel must send it as X-Webhook-Token.
    webhook_token: str = field(default_factory=lambda: os.environ.get("WEBHOOK_TOKEN", ""))
    model_daily_budget_usd: float = field(
        default_factory=lambda: float(os.environ.get("MODEL_DAILY_BUDGET_USD", "5")))

    # Second provider, used when the main one fails. Empty key = go straight to keywords.
    backup_model: str = field(default_factory=lambda: os.environ.get("BACKUP_MODEL", "gpt-oss-120b"))
    backup_api_key: str = field(default_factory=lambda: os.environ.get("CEREBRAS_API_KEY", ""))
    backup_url: str = field(default_factory=lambda: os.environ.get("BACKUP_URL", "https://api.cerebras.ai/v1"))

    model_timeout_s: float = 7.0        # main model, including one retry
    backup_timeout_s: float = 5.0
    model_messages_per_hour: int = 60   # per customer; above this, keywords only
    gap_wait_s: float = 2.0             # how long to hold a message whose predecessor has not arrived
    turn_wait_s: float = 16.0           # how long to wait for an earlier message still being processed
    event_lease_s: int = 45             # after this, another worker may take over an unfinished event
    duplicate_wait_s: float = 30.0

    # The provider can answer 12 s after moving the money, so the timeout must be longer than that.
    payment_timeout_s: float = field(
        default_factory=lambda: float(os.environ.get("PAYMENT_TIMEOUT_S", "15")))
    refund_lease_s: int = 30            # must exceed payment_timeout_s + the lookup before it
    refund_max_attempts: int = 12
    refund_workers: int = 4
