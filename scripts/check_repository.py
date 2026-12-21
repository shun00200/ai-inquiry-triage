"""Check tracked content without printing any secret value. Uses Git's index in precommit mode."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

from app.jev_runtime import credentials_path

ROOT = Path(__file__).resolve().parents[1]


def has_key_assignment(content):
    for line in content.splitlines():
        match = re.match(r"^[+ ]?[ \t]*(?:export[ \t]+)?TYPESAFE_API_KEY[ \t]*=(.*)$", line)
        if match:
            value = match[1].strip()
            if value and value not in {'""', "''"} and not value.startswith("#"):
                return True
    return False


def main():
    staged = "--staged" in sys.argv
    names = (
        subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
        .stdout.decode()
        .split("\0")
    )
    config = dotenv_values(ROOT / ".env")
    external_key_path = credentials_path()
    external_values = (
        dotenv_values(external_key_path, interpolate=False)
        if external_key_path.is_file() and not external_key_path.is_symlink()
        else {}
    )
    secrets = [
        config.get("API_AUTH_TOKEN"),
        config.get("TYPESAFE_API_KEY"),
        os.environ.get("API_AUTH_TOKEN"),
        os.environ.get("TYPESAFE_API_KEY"),
        external_values.get("TYPESAFE_API_KEY"),
    ]
    password_file = ROOT / ".local" / "pg-password"
    if password_file.exists():
        secrets.append(password_file.read_text().strip())
    account_file = ROOT / ".local" / "google-account.json"
    if account_file.exists():
        accounts = json.loads(account_file.read_text())
        secrets.extend(accounts.get(key) for key in ("gmail_account", "gas_account"))
    for filename, keys in (
        (
            "gas-script-properties.json",
            (
                "API_BASE_URL",
                "API_AUTH_TOKEN",
                "GMAIL_ACCOUNT",
                "SYNTHETIC_SENDER",
                "SPREADSHEET_ID",
            ),
        ),
        ("google-resources.json", ("script_id", "spreadsheet_id")),
    ):
        private_file = ROOT / ".local" / filename
        if private_file.exists():
            private_values = json.loads(private_file.read_text())
            secrets.extend(private_values.get(key) for key in keys)
    patterns = [
        r"gh[pousr]_[A-Za-z0-9]{20,}",
        r"github_pat_[A-Za-z0-9_]{20,}",
        r"AIza[0-9A-Za-z_-]{30,}",
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        r"(?i)[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?:gmail|googlemail)\.com\b",
    ]
    errors = []
    count = 0

    def has_secret(content):
        return (
            any(
                value and len(value) >= 8 and value.casefold() in content.casefold()
                for value in secrets
            )
            or any(re.search(pattern, content) for pattern in patterns)
            or has_key_assignment(content)
        )

    if "--history" in sys.argv:
        history = subprocess.run(
            ["git", "log", "--all", "--format=fuller", "-p", "--no-ext-diff"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8", errors="replace")
        if has_secret(history):
            errors.append("private value detected in Git history; do not push")
    if "--commit-message" in sys.argv:
        message_path = Path(sys.argv[sys.argv.index("--commit-message") + 1])
        if has_secret(message_path.read_text()):
            errors.append("private value detected in commit message")
    for name in filter(None, names):
        path = Path(name)
        if (
            path.parts[0] in {".local", ".venv", "secrets", "credentials", "data", "logs"}
            or (path.name.startswith(".env") and path.name != ".env.example")
            or path.name in {".clasp.json", ".clasprc.json"}
            or path.suffix in {".dump", ".key", ".pem", ".p12", ".log", ".sqlite", ".db"}
        ):
            errors.append(f"forbidden tracked file: {name}")
            continue
        data = (
            subprocess.run(
                ["git", "show", f":{name}"], cwd=ROOT, capture_output=True, check=True
            ).stdout
            if staged
            else (ROOT / name).read_bytes()
        )
        content = data.decode("utf-8")
        if any(
            value and len(value) >= 8 and value.casefold() in content.casefold()
            for value in secrets
        ):
            errors.append(f"local secret detected: {name}")
        if any(re.search(pattern, content) for pattern in patterns) or has_key_assignment(content):
            errors.append(f"credential pattern detected: {name}")
        if path.suffix == ".json":
            json.loads(content)
        if path.suffix == ".md":
            if content.count("```") % 2:
                errors.append(f"unclosed fence: {name}")
            for target in re.findall(r"\]\(([^)]+)\)", content):
                if "://" not in target and not (ROOT / path.parent / target.split("#")[0]).exists():
                    errors.append(f"broken local link: {name}")
            for block in re.findall(r"```json\n(.*?)\n```", content, re.S):
                json.loads(block)
        count += 1
    if errors:
        print("\n".join(errors))
        raise SystemExit(1)
    print(f"Repository checks passed: {count} files; links, JSON, secret exclusions")


if __name__ == "__main__":
    main()
