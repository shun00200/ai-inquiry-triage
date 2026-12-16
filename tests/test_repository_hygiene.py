import json
import subprocess

import pytest

from scripts import check_repository


@pytest.mark.parametrize("value", ["", '""', "''", " # server-side only"])
def test_empty_key_template_is_allowed(value):
    assert not check_repository.has_key_assignment("TYPESAFE_API_KEY=" + value)


def test_nonempty_assignment_is_blocked_even_without_matching_local_key():
    assert check_repository.has_key_assignment("+TYPESAFE_API_KEY=unknown-synthetic-credential")


def tracked_file(root, content):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "document.txt").write_text(content)
    subprocess.run(["git", "-C", str(root), "add", "document.txt"], check=True)


def test_gmail_address_cannot_enter_tracked_files(tmp_path, monkeypatch, capsys):
    address = "synthetic" + "@" + "gmail.com"
    tracked_file(tmp_path, address.upper())
    monkeypatch.setattr(check_repository, "ROOT", tmp_path)
    with pytest.raises(SystemExit):
        check_repository.main()
    output = capsys.readouterr().out
    assert "credential pattern detected" in output
    assert address.casefold() not in output.casefold()


def test_private_account_is_checked_even_for_non_gmail_domains(tmp_path, monkeypatch, capsys):
    address = "private-operator@example.invalid"
    tracked_file(tmp_path, address.upper())
    local = tmp_path / ".local"
    local.mkdir()
    (local / "google-account.json").write_text(json.dumps({"gmail_account": address}))
    monkeypatch.setattr(check_repository, "ROOT", tmp_path)
    with pytest.raises(SystemExit):
        check_repository.main()
    output = capsys.readouterr().out
    assert "local secret detected" in output
    assert address.casefold() not in output.casefold()


def test_deployed_google_resource_identifier_cannot_be_tracked(tmp_path, monkeypatch, capsys):
    identifier = "private-generated-spreadsheet-identifier"
    tracked_file(tmp_path, identifier)
    local = tmp_path / ".local"
    local.mkdir()
    (local / "google-resources.json").write_text(json.dumps({"spreadsheet_id": identifier}))
    monkeypatch.setattr(check_repository, "ROOT", tmp_path)
    with pytest.raises(SystemExit):
        check_repository.main()
    output = capsys.readouterr().out
    assert "local secret detected" in output
    assert identifier not in output


def test_external_jev_key_is_rejected_in_staged_content(tmp_path, monkeypatch, capsys):
    key = "synthetic-jevenv-" + "private" * 5
    repository = tmp_path / "repository"
    tracked_file(repository, key)
    key_file = tmp_path / "jev.env"
    key_file.write_text("TYPESAFE_API_KEY=" + key + "\n")
    monkeypatch.setattr(check_repository, "ROOT", repository)
    monkeypatch.setattr(check_repository, "credentials_path", lambda: key_file)
    with pytest.raises(SystemExit):
        check_repository.main()
    output = capsys.readouterr().out
    assert "local secret detected" in output
    assert key not in output


def test_external_key_in_old_commit_blocks_push_even_after_removal(tmp_path, monkeypatch, capsys):
    import sys

    key = "synthetic-history-" + "private" * 5
    repository = tmp_path / "repository"
    tracked_file(repository, key)
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=Synthetic Test",
            "-c",
            "user.email=synthetic@example.invalid",
            "commit",
            "-qm",
            "synthetic fixture",
        ],
        check=True,
    )
    (repository / "document.txt").write_text("safe replacement")
    subprocess.run(["git", "-C", str(repository), "add", "document.txt"], check=True)
    key_file = tmp_path / "jev.env"
    key_file.write_text("TYPESAFE_API_KEY=" + key + "\n")
    monkeypatch.setattr(check_repository, "ROOT", repository)
    monkeypatch.setattr(check_repository, "credentials_path", lambda: key_file)
    monkeypatch.setattr(sys, "argv", ["check_repository.py", "--staged", "--history"])
    with pytest.raises(SystemExit):
        check_repository.main()
    output = capsys.readouterr().out
    assert "Git history" in output
    assert key not in output


def test_private_key_in_commit_message_is_rejected(tmp_path, monkeypatch, capsys):
    import sys

    key = "synthetic-message-" + "private" * 5
    repository = tmp_path / "repository"
    tracked_file(repository, "safe content")
    key_file = tmp_path / "jev.env"
    key_file.write_text("TYPESAFE_API_KEY=" + key + "\n")
    message = tmp_path / "commit-message"
    message.write_text("accidental key: " + key)
    monkeypatch.setattr(check_repository, "ROOT", repository)
    monkeypatch.setattr(check_repository, "credentials_path", lambda: key_file)
    monkeypatch.setattr(sys, "argv", ["check_repository.py", "--commit-message", str(message)])
    with pytest.raises(SystemExit):
        check_repository.main()
    assert key not in capsys.readouterr().out
