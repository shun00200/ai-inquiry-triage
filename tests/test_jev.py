import json

import httpx
import pytest

from app.classifiers import CATEGORY_CRITERIA, URGENCY_CRITERIA, JevClassifier, ProviderFailure


@pytest.fixture
def inquiry(inquiry):
    return inquiry.model_copy(
        update={
            "subject": "[TRIAGE-DEMO] 架空の発送状況",
            "body": "検証用の架空問い合わせです。架空商品の発送予定日を教えてください。",
        }
    )


def response_body():
    def answer(options, chosen):
        return {
            "type": "choice",
            "choice": chosen,
            "confidence": 1.0,
            "probabilities": {key: float(key == chosen) for key in options},
        }

    return {
        "model": "jev-1.14.0",
        "answers": {
            "category": answer(CATEGORY_CRITERIA, "配送"),
            "urgency": answer(URGENCY_CRITERIA, "低"),
        },
    }


def enabled(settings):
    return settings.model_copy(
        update={
            "allow_jev_egress": True,
            "jev_synthetic_only_ack": True,
            "typesafe_api_key": type(settings.api_auth_token)("synthetic-provider-key"),
        }
    )


@pytest.mark.parametrize(
    "updates",
    [
        {},
        {"allow_jev_egress": True},
        {"jev_synthetic_only_ack": True},
    ],
)
def test_disabled_never_reaches_transport(settings, inquiry, updates):
    def forbidden(request):
        pytest.fail("External transport must not run")

    adapter = JevClassifier(settings.model_copy(update=updates), httpx.MockTransport(forbidden))
    with pytest.raises(ProviderFailure, match="provider_disabled"):
        adapter.classify(inquiry)


def test_missing_key_never_reaches_transport(settings, inquiry):
    config = enabled(settings).model_copy(
        update={"typesafe_api_key": type(settings.api_auth_token)("")}
    )
    with pytest.raises(ProviderFailure, match="provider_unconfigured"):
        JevClassifier(config).classify(inquiry)


def test_official_contract_omits_email_metadata(settings, inquiry):
    def transport(request):
        assert str(request.url) == "https://api.typesafe.ai/v1/systemone"
        body = json.loads(request.content)
        assert set(body["state"]) == {"subject", "body"}
        assert inquiry.source_message_id not in request.content.decode()
        assert set(body["questions"]) == {"category", "urgency"}
        return httpx.Response(200, json=response_body())

    result = JevClassifier(enabled(settings), httpx.MockTransport(transport)).classify(inquiry)
    assert result.provider == "jev" and result.category_probability == 1.0


@pytest.mark.parametrize(
    "status,reason",
    [
        (301, "provider_error"),
        (302, "provider_error"),
        (401, "provider_auth_error"),
        (403, "provider_access_denied"),
        (429, "provider_rate_limited"),
        (500, "provider_error"),
        (529, "provider_overloaded"),
    ],
)
def test_http_errors_never_redirect_or_retry(settings, inquiry, status, reason):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(status, headers={"Location": "https://example.invalid/collect"})

    with pytest.raises(ProviderFailure, match=reason):
        JevClassifier(enabled(settings), httpx.MockTransport(transport)).classify(inquiry)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "updates,reason",
    [
        ({"subject": "通常のお問い合わせ"}, "synthetic_marker_required"),
        ({"body": "これは実メールを想定した本文です。"}, "synthetic_marker_required"),
        (
            {"body": "検証用の架空問い合わせです。連絡先は private@example.invalid です。"},
            "sensitive_input_detected",
        ),
    ],
)
def test_direct_adapter_blocks_non_synthetic_or_sensitive_input(settings, inquiry, updates, reason):
    def forbidden(request):
        pytest.fail("Rejected input must never reach the provider")

    with pytest.raises(ProviderFailure, match=reason):
        JevClassifier(enabled(settings), httpx.MockTransport(forbidden)).classify(
            inquiry.model_copy(update=updates)
        )


def test_real_probabilities_are_not_mock_constants(settings, inquiry):
    body = response_body()
    body["answers"]["category"]["probabilities"].update({"配送": 0.84, "返品・交換": 0.16})
    body["answers"]["urgency"]["probabilities"].update({"低": 0.63, "中": 0.37})
    body["answers"]["urgency"]["confidence"] = 0.41
    result = JevClassifier(
        enabled(settings), httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    ).classify(inquiry)
    assert result.category_probability == 0.84
    assert result.urgency_probability == 0.63
    assert result.urgency_confidence == 0.41


def test_api_persists_jev_result_and_replay_does_not_reclassify(
    database, settings, inquiry, monkeypatch
):
    from fastapi.testclient import TestClient

    from app.api import create_app

    monkeypatch.setattr("app.api.session_factory", lambda config: database)
    calls = []
    body = response_body()
    body["answers"]["urgency"]["probabilities"].update({"低": 0.63, "中": 0.37})

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json=body)

    config = enabled(settings).model_copy(update={"classifier_mode": "jev"})
    app = create_app(config, JevClassifier(config, httpx.MockTransport(transport)))
    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer " + config.api_auth_token.get_secret_value()
        payload = inquiry.model_dump(mode="json")
        created = client.post("/v1/inquiries", json=payload)
        assert created.status_code == 201
        stored = client.get("/v1/inquiries/" + created.json()["id"]).json()
        assert stored["provider"] == "jev" and stored["model_version"] == "jev-1.14.0"
        assert stored["urgency_probability"] == 0.63
        assert stored["requires_review"] is True
        assert stored["review_reasons"] == ["low_urgency_probability"]
        assert client.post("/v1/inquiries", json=payload).json() == stored
        assert len(calls) == 1


def test_timeout_has_only_safe_reason(settings, inquiry):
    def transport(request):
        raise httpx.ReadTimeout("synthetic sensitive error, must not escape")

    with pytest.raises(ProviderFailure, match="^provider_timeout$"):
        JevClassifier(enabled(settings), httpx.MockTransport(transport)).classify(inquiry)


@pytest.mark.parametrize(
    "mutation", ["bad_probability", "missing_answer", "wrong_model", "bad_choice"]
)
def test_malformed_model_results_are_rejected(settings, inquiry, mutation):
    body = response_body()
    if mutation == "bad_probability":
        body["answers"]["category"]["probabilities"]["配送"] = 4.0
    elif mutation == "missing_answer":
        del body["answers"]["urgency"]
    elif mutation == "wrong_model":
        body["model"] = "unexpected-version"
    else:
        body["answers"]["category"]["choice"] = "unlisted-category"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    with pytest.raises(ProviderFailure, match="invalid_provider_response"):
        JevClassifier(enabled(settings), transport).classify(inquiry)
