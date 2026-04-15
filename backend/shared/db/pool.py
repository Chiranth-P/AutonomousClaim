"""
Shared asyncpg pool factory.
Registers JSONB codec on every connection so native Python dicts/lists
round-trip correctly with PostgreSQL JSONB columns.
"""
import json
import os
import asyncpg


async def _init_connection(conn: asyncpg.Connection) -> None:
    """Called for every new connection in the pool."""
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )
    await conn.set_type_codec(
        "json",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )


async def create_pool(
    url: str | None = None,
    min_size: int = 2,
    max_size: int = 5,
) -> asyncpg.Pool:
    dsn = url or os.getenv(
        "POSTGRES_URL",
        "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim",
    )
    return await asyncpg.create_pool(
        dsn,
        min_size=min_size,
        max_size=max_size,
        init=_init_connection,
    )
