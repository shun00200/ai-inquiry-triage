"""Local Jev credentials live outside every Git checkout, never in command arguments."""

import json
import os
import re
import stat
import subprocess
import tempfile
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, field_validator


class JevSetupError(Exception):
    """Fixed codes only; paths, credentials and raw validation errors must not escape."""


class JevCredentials(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    key: SecretStr
    model: str = "jev-1.14.0"

    @field_validator("key")
    @classmethod
    def valid_key(cls, value):
        raw = value.get_secret_value()
        if not 16 <= len(raw) <= 512 or not raw.isascii() or any(c.isspace() for c in raw):
            raise ValueError("invalid_key_format")
        return value

    @field_validator("model")
    @classmethod
    def pinned_model(cls, value):
        if not re.fullmatch(r"jev-\d+\.\d+\.\d+", value):
            raise ValueError("pinned_model_required")
        return value


def credentials_path() -> Path:
    return Path.home() / ".config" / "ai-inquiry-triage" / "jev.env"


def outside_git(path: Path):
    if path.is_symlink() or path.parent.is_symlink():
        raise JevSetupError("jev_credentials_symlink_rejected")
    parent = path.resolve().parent
    while not parent.exists():
        parent = parent.parent
    result = subprocess.run(
        [
            "git",
            "-C",
            str(parent),
            "rev-parse",
            "--is-inside-work-tree",
            "--is-inside-git-dir",
            "--is-bare-repository",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0 and "true" in result.stdout.splitlines():
        raise JevSetupError("jev_credentials_must_be_outside_git")


def read_credentials() -> JevCredentials:
    path = credentials_path()
    outside_git(path)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor) as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
                raise JevSetupError("jev_credentials_permissions_must_be_600")
            values = dotenv_values(stream=StringIO(file.read()), interpolate=False)
        return JevCredentials(
            key=values.get("TYPESAFE_API_KEY") or "", model=values.get("JEV_MODEL") or "jev-1.14.0"
        )
    except FileNotFoundError:
        raise JevSetupError("jev_credentials_missing_run_configure") from None
    except (OSError, UnicodeError, ValidationError):
        raise JevSetupError("jev_credentials_invalid") from None


def save_credentials(key: str, model: str):
    path = credentials_path()
    outside_git(path)
    try:
        credentials = JevCredentials(key=key, model=model)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        # Atomic replacement also prevents following an existing credential-file symlink.
        descriptor, temporary = tempfile.mkstemp(prefix=".jev-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w") as file:
                file.write(
                    "TYPESAFE_API_KEY=" + json.dumps(credentials.key.get_secret_value()) + "\n"
                )
                file.write("JEV_MODEL=" + credentials.model + "\n")
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except (OSError, ValidationError):
        raise JevSetupError("jev_credentials_not_saved") from None


def classifier_environment(mode: str) -> dict[str, str]:
    if mode == "mock":
        return {
            "CLASSIFIER_MODE": "mock",
            "ALLOW_JEV_EGRESS": "false",
            "JEV_SYNTHETIC_ONLY_ACK": "false",
            "TYPESAFE_API_KEY": "",
        }
    if mode != "jev":
        raise JevSetupError("invalid_classifier_mode")
    credentials = read_credentials()
    return {
        "CLASSIFIER_MODE": "jev",
        "ALLOW_JEV_EGRESS": "true",
        "JEV_SYNTHETIC_ONLY_ACK": "true",
        "TYPESAFE_API_KEY": credentials.key.get_secret_value(),
        "JEV_MODEL": credentials.model,
    }
