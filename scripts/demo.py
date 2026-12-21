"""Send ONLY bundled synthetic data to a localhost API. Never print authentication."""

import json
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def main():
    config = dotenv_values(ROOT / ".env")
    token = config.get("API_AUTH_TOKEN")
    if not token:
        raise SystemExit("Set up the local .env first")
    samples = json.loads((ROOT / "examples" / "synthetic-inquiries.json").read_text())
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            follow_redirects=False,
            timeout=20,
        ) as client:
            for sample in samples:
                response = client.post("/v1/inquiries", json=sample)
                if response.status_code not in {200, 201}:
                    raise SystemExit(f"Demo failed: HTTP {response.status_code}")
                result = response.json()
                print(
                    json.dumps(
                        {
                            key: result[key]
                            for key in (
                                "id",
                                "status",
                                "provider",
                                "category",
                                "urgency",
                                "department",
                            )
                        },
                        ensure_ascii=False,
                    )
                )
    except httpx.HTTPError:
        raise SystemExit("Local API is unavailable; start it before running the demo") from None


if __name__ == "__main__":
    main()
