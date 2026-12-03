"""Shared fixtures. DB tests use an isolated database (TEST_DATABASE_URL, name p48_test*).

Every DB fixture truncates the tables first, so never point TEST_DATABASE_URL at real data.
"""

import os
import secrets
from datetime import UTC, datetime

import httpx
import pytest_asyncio
from sqlalchemy import text

from app.config import Settings
from app.contracts import DatasetCreate, Principal
from app.db import Database
from app.main import create_app
from app.service import LifecycleService

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL", "postgresql+asyncpg://p48:p48localdev@127.0.0.1:55472/p48_test"
)
TABLES = [
    "audit_events",
    "disposal_certificates",
    "external_operations",
    "legal_holds",
    "lineage_edges",
    "derived_artifacts",
    "data_items",
    "datasets",
    "retention_schedule_versions",
]

KEY_ENGINEER = secrets.token_urlsafe(32)
KEY_GOVERNANCE = secrets.token_urlsafe(32)
KEY_TENANT_B = secrets.token_urlsafe(32)
ENGINEER = Principal(tenant_id="tenant-a", caller_id="engineer-1", role="engineer")
GOVERNANCE = Principal(tenant_id="tenant-a", caller_id="officer-1", role="governance")
TENANT_B = Principal(tenant_id="tenant-b", caller_id="officer-b", role="governance")

SAMPLE_DATASET = {
    "name": "renewal-emails",
    "purpose": "Renewal follow-up for account team",
    "source_name": "crm-export",
    "items": [
        {"content": "Contact Priya at priya.n@example.com about the renewal."},
        {"content": "Q3 roadmap: unreleased pricing tier for SMB accounts."},
        {"content": "Card on file 4111 1111 1111 1111 for the annual plan."},
    ],
}
FAR_FUTURE = datetime(2040, 1, 1, tzinfo=UTC)


def make_settings(allow_simulated_clock: bool = True) -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL,
        auth_keys={
            KEY_ENGINEER: ENGINEER,
            KEY_GOVERNANCE: GOVERNANCE,
            KEY_TENANT_B: TENANT_B,
        },
        allow_simulated_clock=allow_simulated_clock,
    )


def dataset_body(**overrides) -> DatasetCreate:
    payload = {**SAMPLE_DATASET, **overrides}
    return DatasetCreate.model_validate(payload)


def now() -> datetime:
    return datetime.now(UTC)


@pytest_asyncio.fixture
async def db():
    database = Database(TEST_DATABASE_URL)
    await database.initialize()
    async with database.engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    yield database
    await database.close()


@pytest_asyncio.fixture
async def service(db):
    return LifecycleService(db, make_settings())


@pytest_asyncio.fixture
async def client(db):
    app = create_app(make_settings())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


def headers(key: str, idempotency: str | None = None) -> dict[str, str]:
    value = {"X-API-Key": key}
    if idempotency:
        value["Idempotency-Key"] = idempotency
    return value


async def count_rows(db: Database, table: str, dataset_id: str | None = None) -> int:
    async with db.engine.connect() as connection:
        if dataset_id is None:
            result = await connection.execute(text(f"SELECT count(*) FROM {table}"))
        else:
            result = await connection.execute(
                text(f"SELECT count(*) FROM {table} WHERE dataset_id = :dataset"),
                {"dataset": dataset_id},
            )
        return int(result.scalar_one())


DEFAULT_SCAN_TABLES = ("data_items", "derived_artifacts", "datasets")


async def scan_text(
    db: Database, needle: str, tables: tuple[str, ...] = DEFAULT_SCAN_TABLES
) -> int:
    """Count rows in the given content-bearing tables that contain the needle. Used to prove erasure."""
    total = 0
    async with db.engine.connect() as connection:
        for table in tables:
            column = "content" if table != "datasets" else "purpose"
            result = await connection.execute(
                text(f"SELECT count(*) FROM {table} WHERE {column} LIKE :needle"),
                {"needle": f"%{needle}%"},
            )
            total += int(result.scalar_one())
    return total
