import os
from types import SimpleNamespace

import httpx
import pytest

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


def test_fallback_https_still_requires_an_allowed_host_and_auth(monkeypatch):
    original = httpx.Client
    monkeypatch.setattr(
        https_demo.httpx,
        "Client",
        lambda **kwargs: original(
            **kwargs,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200 if request.url.path == "/health" else 401)
            ),
        ),
    )
    assert https_demo.verify_https("https://synthetic-test.lhr.life")
    assert https_demo.verify_https("https://synthetic-test.app.lhr.life")
    assert not https_demo.verify_https("https://admin.localhost.run")
    assert not https_demo.verify_https("https://synthetic-test.lhr.life.attacker.example")
    assert not https_demo.verify_https("https://localhost.run@attacker.example")


def test_unknown_ssh_host_key_aborts_before_tunneling(monkeypatch, tmp_path):
    monkeypatch.setattr(https_demo, "LOCAL", tmp_path)
    monkeypatch.setattr(https_demo.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=""))
    with pytest.raises(RuntimeError, match="host key could not be verified"):
        https_demo.ssh_command()
    assert not (tmp_path / "ssh-known-hosts").exists()


def test_pinned_ssh_uses_no_personal_credentials(monkeypatch, tmp_path):
    import base64
    import hashlib

    key = base64.b64encode(b"synthetic-host-key").decode()
    fingerprint = "SHA256:" + base64.b64encode(
        hashlib.sha256(b"synthetic-host-key").digest()
    ).decode().rstrip("=")
    monkeypatch.setattr(https_demo, "LOCAL", tmp_path)
    monkeypatch.setattr(https_demo, "SSH_FINGERPRINT", fingerprint)
    monkeypatch.setattr(
        https_demo.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout=f"localhost.run ssh-ed25519 {key}\n"),
    )
    command = https_demo.ssh_command()
    assert "StrictHostKeyChecking=yes" in command
    assert "IdentityAgent=none" in command
    assert "IdentityFile=/dev/null" in command
    assert "nokey@localhost.run" in command
    assert (tmp_path / "ssh-known-hosts").stat().st_mode & 0o777 == 0o600


def test_provider_specific_process_marker():
    assert https_demo.tunnel_marker({}).endswith("/tunnel.log")
    assert https_demo.tunnel_marker({"provider": "localhost-run"}).endswith("/ssh-known-hosts")


def test_jev_start_aborts_before_starting_any_process_without_key(tmp_path, monkeypatch):
    import sys

    from app.jev_runtime import JevSetupError

    monkeypatch.setattr(https_demo, "LOCAL", tmp_path)
    monkeypatch.setattr(https_demo, "STATE", tmp_path / "runtime.json")
    monkeypatch.setattr(sys, "argv", ["https_demo.py", "start", "--classifier", "jev"])

    def missing(mode):
        assert mode == "jev"
        raise JevSetupError("jev_credentials_missing_run_configure")

    monkeypatch.setattr(https_demo, "classifier_environment", missing)
    monkeypatch.setattr(
        https_demo.subprocess, "Popen", lambda *a, **kw: pytest.fail("No process may start")
    )
    with pytest.raises(JevSetupError, match="credentials_missing"):
        https_demo.main()
