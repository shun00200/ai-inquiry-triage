import os

import httpx

from scripts import https_demo


def test_wrong_process_marker_is_never_treated_as_owned():
    assert https_demo.owned_process(os.getpid(), "unrelated-private-process-marker") is False


def test_https_check_requires_tls_and_auth_boundary(monkeypatch):
    original = httpx.Client
    requests = []

    def transport(request):
        requests.append(request)
        return httpx.Response(200 if request.url.path == "/health" else 401)

    monkeypatch.setattr(
        https_demo.httpx,
        "Client",
        lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(transport)),
    )
    assert https_demo.verify_https("https://synthetic-test.trycloudflare.com")
    assert len(requests) == 2
    assert all("authorization" not in request.headers for request in requests)
    assert not https_demo.verify_https("http://synthetic-test.trycloudflare.com")


def test_https_check_rejects_an_unprotected_api(monkeypatch):
    original = httpx.Client
    monkeypatch.setattr(
        https_demo.httpx,
        "Client",
        lambda **kwargs: original(
            **kwargs, transport=httpx.MockTransport(lambda request: httpx.Response(200))
        ),
    )
    assert not https_demo.verify_https("https://synthetic-test.trycloudflare.com")
