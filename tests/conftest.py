import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.api import create_app
from app.config import Settings
from app.schemas import InquiryInput

TEST_TOKEN = "synthetic-unit-test-token-not-for-deployment"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://test@127.0.0.1/triage_test",
        api_auth_token=TEST_TOKEN,
        classifier_mode="mock",
        allow_jev_egress=False,
        jev_synthetic_only_ack=False,
        typesafe_api_key="",
    )


@pytest.fixture
def inquiry():
    return InquiryInput(
        source_message_id="synthetic-001",
        received_at="2026-12-16T10:00:00+09:00",
        subject="架空の発送状況",
        body="架空の商品について、発送予定日を教えてください。",
    )


@pytest.fixture
def database():
    raw = os.environ.get("TEST_DATABASE_URL") or dotenv_values(ROOT / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not raw:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("A dedicated TEST_DATABASE_URL is required", pytrace=False)
        pytest.skip("Set TEST_DATABASE_URL for PostgreSQL integration tests")
    url = make_url(raw)
    if not (url.database or "").endswith("_test") or url.host not in {"127.0.0.1", "localhost"}:
        pytest.fail("Tests require a localhost database ending in _test", pytrace=False)
    schema = "test_" + uuid4().hex
    admin = create_engine(url, hide_parameters=True)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        url,
        hide_parameters=True,
        connect_args={"options": f"-c search_path={schema} -c statement_timeout=5000"},
    )
    config = Config(str(ROOT / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    try:
        yield engine, sessionmaker(engine, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def client(database, settings, monkeypatch):
    monkeypatch.setattr("app.api.session_factory", lambda config: database)
    with TestClient(create_app(settings)) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        yield client
