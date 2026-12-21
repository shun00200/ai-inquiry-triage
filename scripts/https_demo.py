"""Manage a temporary authenticated HTTPS demo. No system service or paid account."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

from app.jev_runtime import JevSetupError, classifier_environment

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
STATE = LOCAL / "https-runtime.json"
ENDPOINT_PATTERN = r"https://[a-z0-9-]+\.(?:trycloudflare\.com|(?:app\.)?lhr\.life|lhr\.rocks)"
SSH_FINGERPRINT = "SHA256:pG6qrBxubYfWa1Zadu/V0NUgjEDiBds/7e2xzte/QNM"


def private_write(path: Path, content: str):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(content)
    os.chmod(path, 0o600)


def owned_process(pid, marker):
    if not isinstance(pid, int):
        return False
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True
    )
    return result.returncode == 0 and marker in result.stdout


def tunnel_marker(state):
    filename = "ssh-known-hosts" if state.get("provider") == "localhost-run" else "tunnel.log"
    return str(LOCAL / filename)


def ssh_command():
    """Pin the official host key; never offer the user's SSH keys or agent."""
    scanned = subprocess.run(
        ["ssh-keyscan", "-T", "10", "-t", "ed25519", "localhost.run"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    keys = []
    for line in scanned.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[:2] != ["localhost.run", "ssh-ed25519"]:
            continue
        try:
            digest = hashlib.sha256(base64.b64decode(parts[2], validate=True)).digest()
        except ValueError:
            continue
        fingerprint = "SHA256:" + base64.b64encode(digest).decode().rstrip("=")
        if fingerprint == SSH_FINGERPRINT:
            keys.append(line)
    if not keys:
        raise RuntimeError("Official localhost.run SSH host key could not be verified")
    known_hosts = LOCAL / "ssh-known-hosts"
    private_write(known_hosts, "\n".join(keys) + "\n")
    return [
        "ssh",
        "-F",
        "/dev/null",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts}",
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        "IdentityAgent=none",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "IdentityFile=/dev/null",
        "-o",
        "PasswordAuthentication=no",
        "-o",
        "KbdInteractiveAuthentication=no",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ExitOnForwardFailure=yes",
        "-R",
        "80:127.0.0.1:8000",
        "nokey@localhost.run",
    ]


def verify_https(endpoint: str) -> bool:
    """Verify TLS and the public health/private API boundary without disclosing a token."""
    if not re.fullmatch(ENDPOINT_PATTERN, endpoint):
        return False
    try:
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=3) as client:
            health = client.get(endpoint + "/health")
            protected = client.get(endpoint + "/v1/inquiries/00000000-0000-0000-0000-000000000000")
            return health.status_code == 200 and protected.status_code == 401
    except httpx.HTTPError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    parser.add_argument("--provider", choices=["cloudflare", "localhost-run"], default="cloudflare")
    parser.add_argument("--classifier", choices=["mock", "jev"], default="mock")
    args = parser.parse_args()
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    markers = {"api_pid": f"--app-dir {ROOT}", "tunnel_pid": tunnel_marker(state)}
    active = {key: owned_process(state.get(key), marker) for key, marker in markers.items()}
    if args.action == "status":
        print(
            f"API={'running' if active['api_pid'] else 'stopped'}; "
            f"HTTPS={'running' if active['tunnel_pid'] else 'stopped'}"
        )
        ready = all(active.values()) and verify_https(state.get("api_base_url", ""))
        print("HTTPS readiness:", "reachable" if ready else "unavailable")
        print("Classifier:", state.get("classifier_mode", "mock"))
        print("Private endpoint and process state: .local/https-runtime.json")
        return
    if args.action == "stop":
        for key in ("tunnel_pid", "api_pid"):
            if active[key]:
                os.kill(state[key], signal.SIGTERM)
        for _ in range(40):
            if not any(owned_process(state.get(key), marker) for key, marker in markers.items()):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Processes are still stopping; retry stop before starting")
        private_write(STATE, json.dumps({"status": "stopped"}, indent=2) + "\n")
        print("Stopped this project's HTTPS/API processes; DB data and secrets retained")
        print("Also stop the GAS trigger if the demo will remain offline")
        return
    if all(active.values()):
        if args.classifier != state.get("classifier_mode", "mock"):
            raise RuntimeError("Stop the existing runtime before changing classifier mode")
        print("HTTPS demo is already running; see the private runtime file")
        return
    if any(active.values()):
        raise RuntimeError("Partial runtime found; run stop before starting a new URL")
    classifier_env = classifier_environment(args.classifier)
    binary = shutil.which("ssh" if args.provider == "localhost-run" else "cloudflared")
    if not binary:
        raise RuntimeError(
            "Install the selected tunnel client from its official distribution first"
        )
    command = ssh_command() if args.provider == "localhost-run" else None
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError("Port 8000 is already occupied; refusing to expose another process")
    config = dotenv_values(ROOT / ".env")
    if not config.get("API_AUTH_TOKEN") or not config.get("DATABASE_URL"):
        raise RuntimeError("Set up the private local PostgreSQL environment first")
    result = subprocess.run(
        [sys.executable, "scripts/local_postgres.py", "start"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError("Local PostgreSQL failed to start")
    env = {
        **os.environ,
        "DATABASE_URL": config["DATABASE_URL"],
        "API_AUTH_TOKEN": config["API_AUTH_TOKEN"],
        **classifier_env,
    }
    private_write(LOCAL / "api.log", "")
    with (LOCAL / "api.log").open("a") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--app-dir",
                str(ROOT),
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--no-access-log",
                "--no-proxy-headers",
            ],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    state = {
        "api_pid": process.pid,
        "status": "starting",
        "provider": args.provider,
        "classifier_mode": args.classifier,
    }
    private_write(STATE, json.dumps(state))
    with httpx.Client(trust_env=False, timeout=3) as client:
        for _ in range(40):
            if process.poll() is not None:
                raise RuntimeError("API failed; inspect the private api.log")
            try:
                if client.get("http://127.0.0.1:8000/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("Local health check timed out; run stop")
    private_write(LOCAL / "tunnel-config.yml", "no-autoupdate: true\n")
    private_write(LOCAL / "tunnel.log", "")
    with (LOCAL / "tunnel.log").open("a") as log:
        tunnel = subprocess.Popen(
            command
            or [
                binary,
                "tunnel",
                "--config",
                str(LOCAL / "tunnel-config.yml"),
                "--url",
                "http://127.0.0.1:8000",
                "--protocol",
                "http2",
                "--no-autoupdate",
                "--logfile",
                str(LOCAL / "tunnel.log"),
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    state["tunnel_pid"] = tunnel.pid
    private_write(STATE, json.dumps(state))
    endpoint = None
    for _ in range(90):
        if tunnel.poll() is not None:
            raise RuntimeError("HTTPS tunnel failed; inspect the private tunnel.log; run stop")
        matches = re.findall(ENDPOINT_PATTERN, (LOCAL / "tunnel.log").read_text())
        if matches:
            endpoint = matches[-1]
            break
        time.sleep(0.5)
    if not endpoint:
        raise RuntimeError("HTTPS URL was not issued; inspect the private log; run stop")
    state.update(api_base_url=endpoint, status="checking_https")
    private_write(STATE, json.dumps(state, indent=2) + "\n")
    for _ in range(20):
        if verify_https(endpoint):
            break
        time.sleep(1)
    else:
        raise RuntimeError("DNS/HTTPS is not ready; run stop and start to obtain another test URL")
    state["status"] = "running"
    private_write(STATE, json.dumps(state, indent=2) + "\n")
    properties_path = LOCAL / "gas-script-properties.json"
    properties = json.loads(properties_path.read_text()) if properties_path.exists() else {}
    properties.update(API_BASE_URL=endpoint, API_AUTH_TOKEN=config["API_AUTH_TOKEN"])
    private_write(properties_path, json.dumps(properties, ensure_ascii=False, indent=2) + "\n")
    print("Temporary HTTPS started. Endpoint and GAS properties saved privately under .local/")
    print("URL changes on restart; update GAS API_BASE_URL. PC sleep or shutdown stops access.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, JevSetupError, httpx.HTTPError, subprocess.TimeoutExpired) as error:
        message = (
            str(error)
            if isinstance(error, (RuntimeError, JevSetupError))
            else "HTTPS operation failed"
        )
        print(message, file=sys.stderr)
        raise SystemExit(1) from None
