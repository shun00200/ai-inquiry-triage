"""Manually confirm one localhost demo inquiry using the current revision."""

import argparse
from pathlib import Path
from uuid import UUID

import httpx
from dotenv import dotenv_values

from app.schemas import Category, Urgency


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", type=UUID)
    parser.add_argument("--category", choices=list(Category), required=True)
    parser.add_argument("--urgency", choices=list(Urgency), required=True)
    args = parser.parse_args()
    token = dotenv_values(Path(__file__).resolve().parents[1] / ".env").get("API_AUTH_TOKEN")
    if not token:
        raise SystemExit("Set up the private local .env first")
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8000",
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            follow_redirects=False,
            timeout=20,
        ) as client:
            current = client.get(f"/v1/inquiries/{args.id}")
            if current.status_code != 200 or current.json()["status"] != "review_required":
                raise SystemExit("Inquiry not available for review")
            response = client.patch(
                f"/v1/inquiries/{args.id}/review",
                json={
                    "revision": current.json()["revision"],
                    "final_category": args.category,
                    "final_urgency": args.urgency,
                },
            )
            if response.status_code != 200:
                raise SystemExit(f"Review failed: HTTP {response.status_code}; fetch latest state")
            print(f"Confirmed: {args.id}; revision={response.json()['revision']}")
    except httpx.HTTPError:
        raise SystemExit("Local API unavailable") from None


if __name__ == "__main__":
    main()
