import json
import subprocess

import pytest

from scripts import check_repository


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
