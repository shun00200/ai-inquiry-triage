import json

import httpx
import pytest

from app.classifiers import CATEGORY_CRITERIA, URGENCY_CRITERIA, JevClassifier, ProviderFailure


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


@pytest.mark.parametrize("status", [301, 302, 401, 429, 500])
def test_http_errors_never_redirect_or_retry(settings, inquiry, status):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(status, headers={"Location": "https://example.invalid/collect"})

    with pytest.raises(ProviderFailure, match="provider_error"):
        JevClassifier(enabled(settings), httpx.MockTransport(transport)).classify(inquiry)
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
