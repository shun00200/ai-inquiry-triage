import getpass
import json
import subprocess
import sys
import warnings

import pytest

from app import jev_runtime
from app.jev_runtime import JevSetupError
from scripts import jev

FAKE_KEY = "synthetic-local-only-" + "secret" * 5


@pytest.fixture
def credential_file(tmp_path, monkeypatch):
    path = tmp_path / "config" / "jev.env"
    monkeypatch.setattr(jev_runtime, "credentials_path", lambda: path)
    return path


def test_key_is_private_outside_git_and_never_in_repr(credential_file):
    jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    assert credential_file.stat().st_mode & 0o777 == 0o600
    assert credential_file.parent.stat().st_mode & 0o777 == 0o700
    credentials = jev_runtime.read_credentials()
    assert credentials.key.get_secret_value() == FAKE_KEY
    assert FAKE_KEY not in repr(credentials)
    assert jev_runtime.classifier_environment("jev")["CLASSIFIER_MODE"] == "jev"
    assert jev_runtime.classifier_environment("mock")["TYPESAFE_API_KEY"] == ""


def test_missing_key_never_falls_back_to_mock(credential_file):
    with pytest.raises(JevSetupError, match="jev_credentials_missing"):
        jev_runtime.classifier_environment("jev")
    with pytest.raises(JevSetupError, match="invalid_classifier_mode"):
        jev_runtime.classifier_environment("other")


def test_credentials_inside_git_are_rejected_even_when_ignored(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("config/\n")
    path = tmp_path / "config" / "jev.env"
    monkeypatch.setattr(jev_runtime, "credentials_path", lambda: path)
    with pytest.raises(JevSetupError, match="outside_git"):
        jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    assert not path.exists()


def test_symlink_and_public_permissions_are_rejected(credential_file, tmp_path):
    jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    credential_file.chmod(0o644)
    with pytest.raises(JevSetupError, match="permissions"):
        jev_runtime.read_credentials()
    credential_file.unlink()
    target = tmp_path / "other"
    target.write_text("do not touch")
    credential_file.symlink_to(target)
    with pytest.raises(JevSetupError, match="symlink"):
        jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    assert target.read_text() == "do not touch"


def test_invalid_key_or_alias_does_not_get_saved(credential_file):
    for key, model in [("short", "jev-1.14.0"), (FAKE_KEY, "jev-latest")]:
        with pytest.raises(JevSetupError, match="not_saved") as error:
            jev_runtime.save_credentials(key, model)
        assert FAKE_KEY not in str(error.value)
    assert not credential_file.exists()


def test_invalid_private_file_returns_only_fixed_error(credential_file):
    jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    credential_file.write_text("TYPESAFE_API_KEY=" + FAKE_KEY + "\nJEV_MODEL=bad-model\n")
    with pytest.raises(JevSetupError, match="^jev_credentials_invalid$"):
        jev_runtime.read_credentials()


def test_configure_refuses_piped_key(credential_file, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["jev.py", "configure"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(getpass, "getpass", lambda _: pytest.fail("Must not read piped input"))
    with pytest.raises(JevSetupError, match="interactive_terminal_required"):
        jev.main()
    assert not credential_file.exists()


def test_getpass_cannot_fall_back_to_echo(credential_file, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["jev.py", "configure"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def unsafe_input(_):
        warnings.warn("synthetic terminal failure", getpass.GetPassWarning, stacklevel=2)
        pytest.fail("Echo fallback must not happen")

    monkeypatch.setattr(getpass, "getpass", unsafe_input)
    with pytest.raises(JevSetupError, match="hidden_key_entry_unavailable"):
        jev.main()


def test_configure_and_status_never_print_key(credential_file, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["jev.py", "configure"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", lambda _: FAKE_KEY)
    jev.main()
    monkeypatch.setattr(sys, "argv", ["jev.py", "status"])
    jev.main()
    assert FAKE_KEY not in capsys.readouterr().out


def test_check_requires_explicit_egress_before_loading_any_key(credential_file, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["jev.py", "check"])
    with pytest.raises(JevSetupError, match="check_requires"):
        jev.main()


def test_check_uses_only_builtin_synthetic_data(credential_file, monkeypatch, capsys):
    from app.schemas import Classification

    jev_runtime.save_credentials(FAKE_KEY, "jev-1.14.0")
    monkeypatch.setattr(sys, "argv", ["jev.py", "check", "--allow-egress", "--synthetic-only"])

    def classify(self, inquiry):
        assert inquiry.body.startswith("検証用の架空問い合わせです。")
        assert inquiry.source_message_id == "synthetic-jev-connection-check"
        assert self.settings.typesafe_api_key.get_secret_value() == FAKE_KEY
        return Classification(
            provider="jev",
            model_version="jev-1.14.0",
            category="返品・交換",
            urgency="低",
            category_probability=0.87,
            urgency_probability=0.73,
        )

    monkeypatch.setattr(jev.JevClassifier, "classify", classify)
    jev.main()
    output = capsys.readouterr().out
    assert json.loads(output)["urgency_probability"] == 0.73
    assert FAKE_KEY not in output
    assert "架空の商品" not in output
