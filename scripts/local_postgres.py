"""Private localhost-only PostgreSQL cluster; never a system service. No secret output."""

import argparse
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
DATA = LOCAL / "postgres"
PASSWORD_FILE = LOCAL / "pg-password"
PORT = "55432"


def private_write(path: Path, content: str):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(content)


def binary_dir() -> Path:
    explicit = os.environ.get("PG_BIN")
    if explicit and (Path(explicit) / "pg_ctl").is_file():
        return Path(explicit)
    ctl = shutil.which("pg_ctl")
    if ctl:
        return Path(ctl).resolve().parent
    for prefix in ("/opt/homebrew/opt/postgresql@17/bin", "/usr/local/opt/postgresql@17/bin"):
        if (Path(prefix) / "pg_ctl").is_file():
            return Path(prefix)
    raise RuntimeError("PostgreSQL binaries not found. Install PostgreSQL 17 or set PG_BIN.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    args = parser.parse_args()
    binaries = binary_dir()
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    os.chmod(LOCAL, 0o700)

    def run(name, *arguments, env=None, check=True):
        result = subprocess.run(
            [str(binaries / name), *arguments],
            env=env,
            capture_output=True,
            text=True,
        )
        if check and result.returncode:
            raise RuntimeError(f"{name} failed; inspect the private .local directory")
        return result

    running = (
        DATA.exists() and run("pg_ctl", "-D", str(DATA), "status", check=False).returncode == 0
    )
    if args.action == "status":
        print("Local PostgreSQL: running" if running else "Local PostgreSQL: stopped")
        return
    if args.action == "stop":
        if running:
            run("pg_ctl", "-D", str(DATA), "-m", "fast", "-w", "stop")
        print("Local PostgreSQL: stopped (data retained)")
        return
    if not PASSWORD_FILE.exists():
        if DATA.exists():
            raise RuntimeError("Password file missing for existing cluster; no files changed")
        private_write(PASSWORD_FILE, secrets.token_urlsafe(32))
    password = PASSWORD_FILE.read_text().strip()
    env_path = ROOT / ".env"
    prefix = f"postgresql+psycopg://triage:{password}@127.0.0.1:{PORT}/"
    if env_path.exists():
        existing = dotenv_values(env_path)
        if existing.get("DATABASE_URL") != prefix + "triage":
            raise RuntimeError("Existing .env targets another database; refusing to overwrite it")
    else:
        private_write(
            env_path,
            f"DATABASE_URL={prefix}triage\nTEST_DATABASE_URL={prefix}triage_test\n"
            f"API_AUTH_TOKEN={secrets.token_urlsafe(40)}\nCLASSIFIER_MODE=mock\n"
            "ALLOW_JEV_EGRESS=false\nJEV_SYNTHETIC_ONLY_ACK=false\n"
            "TYPESAFE_API_KEY=\nJEV_MODEL=jev-1.14.0\nREVIEW_THRESHOLD=0.80\n",
        )
    if not DATA.exists():
        run(
            "initdb",
            "-D",
            str(DATA),
            "-U",
            "triage",
            "--encoding=UTF8",
            "--locale=C",
            "--auth-host=scram-sha-256",
            "--auth-local=scram-sha-256",
            f"--pwfile={PASSWORD_FILE}",
        )
    if not running:
        run(
            "pg_ctl",
            "-D",
            str(DATA),
            "-l",
            str(LOCAL / "postgres.log"),
            "-o",
            f"-h 127.0.0.1 -p {PORT} -c unix_socket_directories=''",
            "-w",
            "start",
        )
    env = {**os.environ, "PGPASSWORD": password, "PGCONNECT_TIMEOUT": "3"}
    for database in ("triage", "triage_test"):
        result = run(
            "psql",
            "-h",
            "127.0.0.1",
            "-p",
            PORT,
            "-U",
            "triage",
            "-d",
            "postgres",
            "-Atqc",
            f"SELECT 1 FROM pg_database WHERE datname = '{database}'",
            env=env,
        )
        if result.stdout.strip() != "1":
            run("createdb", "-h", "127.0.0.1", "-p", PORT, "-U", "triage", database, env=env)
    print("Local PostgreSQL ready on 127.0.0.1:55432; private configuration in .env")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
