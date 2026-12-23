"""Connections. Every caller picks a scope; row-level security enforces it in the database."""
import json
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from psycopg.rows import dict_row
from psycopg.types.json import set_json_dumps
from psycopg_pool import AsyncConnectionPool

set_json_dumps(partial(json.dumps, default=str, ensure_ascii=False))


class Database:
    def __init__(self, dsn: str):
        self.pool = AsyncConnectionPool(
            dsn, min_size=2, max_size=20, timeout=10, open=False,
            check=AsyncConnectionPool.check_connection, kwargs={"row_factory": dict_row})

    async def open(self):
        await self.pool.open(wait=True, timeout=30)

    async def close(self):
        await self.pool.close()

    async def migrate(self):
        async with self.system() as c:
            await c.execute("SELECT pg_advisory_xact_lock(7001)")
            await c.execute(Path(__file__).with_name("schema.sql").read_text())

    @asynccontextmanager
    async def system(self):
        """Unrestricted. Only for ingest, the refund worker and start-up; never for composing a reply."""
        async with self.pool.connection() as c, c.transaction():
            yield c

    @asynccontextmanager
    async def customer(self, tenant: str, phone: str):
        async with self.system() as c:
            await c.execute("SELECT set_config('app.tenant', %s, true), set_config('app.phone', %s, true)",
                            (tenant, phone))
            await c.execute("SET LOCAL ROLE customer_session")
            yield c

    @asynccontextmanager
    async def staff(self, tenants: list[str]):
        async with self.system() as c:
            await c.execute("SELECT set_config('app.tenants', %s, true)", (",".join(tenants),))
            await c.execute("SET LOCAL ROLE staff_session")
            yield c
