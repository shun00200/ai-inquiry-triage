from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError

from app.api import create_app
from app.classifiers import MockClassifier, ProviderFailure
from app.models import ClassificationResult, Inquiry, now
from app.repository import Repository
from app.rules import decision_values
from tests.conftest import TEST_TOKEN

pytestmark = pytest.mark.integration


def submit(client, inquiry):
    return client.post("/v1/inquiries", json=inquiry.model_dump(mode="json"))


def test_end_to_end_saved_result_replay_and_conflicting_payload(client, inquiry, database):
    created = submit(client, inquiry)
    assert created.status_code == 201, created.text
    result = created.json()
    assert result["status"] == "classified" and result["provider"] == "mock"
    assert result["department"] == "物流・配送担当"
    assert "body" not in result and "subject" not in result and "source_message_id" not in result
    replay = submit(client, inquiry)
    assert replay.status_code == 200 and replay.json() == result
    assert client.get(f"/v1/inquiries/{result['id']}").json() == result
    different = inquiry.model_copy(update={"body": "架空の変更された問い合わせ本文です。"})
    assert submit(client, different).status_code == 409
    with database[1]() as session:
        assert session.scalar(select(func.count()).select_from(Inquiry)) == 1
        assert session.scalar(select(func.count()).select_from(ClassificationResult)) == 1


def test_review_preserves_original_and_rejects_revision_conflicts(client, inquiry):
    payload = inquiry.model_copy(update={"body": "架空の不正利用の疑いがあるアカウントです。"})
    result = submit(client, payload).json()
    assert result["status"] == "review_required" and result["urgency"] == "高"
    endpoint = f"/v1/inquiries/{result['id']}/review"
    review = {"revision": 1, "final_category": "アカウント", "final_urgency": "中"}
    assert client.patch(endpoint, json={**review, "revision": 5}).status_code == 409
    response = client.patch(endpoint, json=review)
    assert response.status_code == 200
    confirmed = response.json()
    assert confirmed["status"] == "reviewed" and confirmed["requires_review"] is False
    assert confirmed["urgency"] == "高" and confirmed["final_urgency"] == "中"
    assert confirmed["department"] == "アカウントサポート" and confirmed["revision"] == 2
    assert confirmed["reviewed_at"] and "high_urgency" in confirmed["review_reasons"]
    assert client.patch(endpoint, json={**review, "revision": 2}).status_code == 409
    assert submit(client, payload).json() == confirmed


def test_non_reviewable_state_cannot_be_reviewed(client, inquiry):
    result = submit(client, inquiry).json()
    response = client.patch(
        f"/v1/inquiries/{result['id']}/review",
        json={
            "revision": 1,
            "final_category": "配送",
            "final_urgency": "低",
        },
    )
    assert response.status_code == 409


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_authentication_covers_api_and_openapi(client, inquiry, headers):
    client.headers.pop("Authorization", None)
    assert client.get("/health").status_code == 200
    assert (
        client.post(
            "/v1/inquiries", json=inquiry.model_dump(mode="json"), headers=headers
        ).status_code
        == 401
    )
    assert client.get("/openapi.json", headers=headers).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"body": " "},
        {"body": "あ" * 10_001},
        {"subject": "あ" * 201},
        {"received_at": "2026-12-16T10:00:00"},
        {"received_at": 1797373200},
        {"received_at": "1797373200"},
        {"source": "other"},
        {"unknown": "sensitive-example"},
        {"source_message_id": "with spaces"},
    ],
)
def test_invalid_input_has_redacted_errors(client, inquiry, changes):
    response = client.post("/v1/inquiries", json={**inquiry.model_dump(mode="json"), **changes})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert inquiry.subject not in response.text and "sensitive-example" not in response.text


def test_streamed_payload_limit_cannot_be_bypassed_without_content_length(client):
    response = client.post(
        "/v1/inquiries",
        content=iter([b"x" * 40_000, b"y" * 40_000]),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_logs_do_not_contain_input_token_or_query(client, inquiry, caplog):
    caplog.set_level("INFO", logger="triage")
    response = client.post(
        "/v1/inquiries?private-query-value=example", json=inquiry.model_dump(mode="json")
    )
    assert response.status_code == 201
    assert "request_id=" in caplog.text
    for secret in [
        inquiry.subject,
        inquiry.body,
        inquiry.source_message_id,
        TEST_TOKEN,
        "private-query-value",
    ]:
        assert secret not in caplog.text


def test_unknown_uuid_and_malformed_json(client):
    assert client.get(f"/v1/inquiries/{uuid4()}").status_code == 404
    assert client.get("/v1/inquiries/not-a-uuid").status_code == 422
    assert client.post("/v1/inquiries", content=b"{bad-json").status_code == 422
    schema = client.get("/openapi.json").json()
    assert "/v1/inquiries" in schema["paths"]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]


def test_storage_commit_failure_is_not_acknowledged(client, inquiry, monkeypatch):
    def fail(payload):
        raise OperationalError("private statement", {}, Exception("private database detail"))

    monkeypatch.setattr(client.app.state.repository, "reserve", fail)
    response = submit(client, inquiry)
    assert response.status_code == 503 and "private" not in response.text


def test_provider_failure_persisted_without_retries(database, settings, inquiry, monkeypatch):
    class Failing:
        calls = 0

        def classify(self, payload):
            self.calls += 1
            raise ProviderFailure("provider_timeout")

    provider = Failing()
    monkeypatch.setattr("app.api.session_factory", lambda config: database)
    with TestClient(create_app(settings, provider)) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        first, replay = submit(client, inquiry), submit(client, inquiry)
        assert first.status_code == 201 and replay.status_code == 200
        result = first.json()
        assert result["category"] is None and result["urgency"] is None
        assert result["requires_review"] and result["review_reasons"] == ["provider_timeout"]
        assert provider.calls == 1


def test_sensitive_input_never_calls_classifier(database, settings, inquiry, monkeypatch):
    class Forbidden:
        def classify(self, payload):
            pytest.fail("Sensitive input must not reach any classifier")

    monkeypatch.setattr("app.api.session_factory", lambda config: database)
    with TestClient(create_app(settings, Forbidden())) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        result = submit(
            client, inquiry.model_copy(update={"body": "架空の連絡先 test@example.invalid です。"})
        ).json()
        assert result["review_reasons"] == ["sensitive_input_detected"]


def test_concurrent_duplicate_runs_classifier_only_once(database, settings, inquiry, monkeypatch):
    entered, release = Event(), Event()

    class Blocking:
        calls = 0

        def classify(self, payload):
            self.calls += 1
            entered.set()
            assert release.wait(10)
            return MockClassifier().classify(payload)

    provider = Blocking()
    monkeypatch.setattr("app.api.session_factory", lambda config: database)
    with TestClient(create_app(settings, provider)) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(submit, client, inquiry)
            try:
                assert entered.wait(10)
                concurrent = submit(client, inquiry)
                assert concurrent.status_code == 202
                assert concurrent.headers["Retry-After"] == "5"
            finally:
                release.set()
            assert first.result(timeout=10).status_code == 201
        assert provider.calls == 1
        assert submit(client, inquiry).status_code == 200


def test_stale_processing_cannot_be_overwritten_by_late_worker(client, inquiry, database):
    repository = Repository(database[1])
    created, reserved = repository.reserve(inquiry)
    assert created
    with database[1].begin() as session:
        session.execute(
            update(Inquiry)
            .where(Inquiry.id == reserved.id)
            .values(updated_at=now() - timedelta(seconds=61))
        )
    response = client.get(f"/v1/inquiries/{reserved.id}")
    assert response.json()["review_reasons"] == ["processing_interrupted"]
    late = repository.finish(reserved.id, decision_values(MockClassifier().classify(inquiry), 0.8))
    assert late.status == "review_required" and late.category is None
    assert late.revision == 2


def test_schema_matches_migrations(database):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.models import Base

    with database[0].connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0001"
        )


def test_concurrent_reviews_only_one_revision_wins(client, inquiry):
    result = submit(
        client,
        inquiry.model_copy(
            update={"subject": "架空の相談", "body": "架空の相談ですが何を質問するか迷っています。"}
        ),
    ).json()
    endpoint = f"/v1/inquiries/{result['id']}/review"
    payload = {"revision": 1, "final_category": "商品", "final_urgency": "低"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(
            pool.map(lambda _: client.patch(endpoint, json=payload).status_code, range(2))
        )
    assert sorted(statuses) == [200, 409]
    assert UUID(result["id"])
