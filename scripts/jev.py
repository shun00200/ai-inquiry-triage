"""Configure a private key or send ONE built-in synthetic check to the official Jev API."""

import argparse
import getpass
import sys
import warnings
from datetime import UTC, datetime

from app.classifiers import JevClassifier, ProviderFailure
from app.config import Settings
from app.jev_runtime import (
    JevSetupError,
    classifier_environment,
    read_credentials,
    save_credentials,
)
from app.schemas import InquiryInput


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["configure", "status", "check"])
    parser.add_argument("--model", default="jev-1.14.0")
    parser.add_argument("--allow-egress", action="store_true")
    parser.add_argument("--synthetic-only", action="store_true")
    args = parser.parse_args()
    if args.action == "configure":
        if not sys.stdin.isatty():
            raise JevSetupError("interactive_terminal_required_no_key_arguments_or_pipes")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass("Jev API key (hidden, saved outside Git): ")
        except getpass.GetPassWarning:
            raise JevSetupError("hidden_key_entry_unavailable") from None
        save_credentials(key, args.model)
        print("Credentials saved outside Git with private permissions. No request sent.")
        return
    if args.action == "status":
        credentials = read_credentials()
        print(f"Jev key: configured (hidden); model: {credentials.model}; no request sent")
        return
    if not args.allow_egress or not args.synthetic_only:
        raise JevSetupError("check_requires_allow_egress_and_synthetic_only")
    values = classifier_environment("jev")
    # The check never loads mailbox data, DB credentials, .env or existing inquiries.
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://unused@127.0.0.1/unused",
        api_auth_token="synthetic-check-token-not-used-for-http",
        classifier_mode="jev",
        allow_jev_egress=True,
        jev_synthetic_only_ack=True,
        typesafe_api_key=values["TYPESAFE_API_KEY"],
        jev_model=values["JEV_MODEL"],
    )
    inquiry = InquiryInput(
        source_message_id="synthetic-jev-connection-check",
        received_at=datetime.now(UTC),
        subject="[TRIAGE-DEMO] 架空商品の返品依頼",
        body="検証用の架空問い合わせです。架空の商品が動かないため返品を希望します。急ぎではありません。",
    )
    result = JevClassifier(settings).classify(inquiry)
    print(result.model_dump_json())  # Validated enums and numbers only, no key or input text.


if __name__ == "__main__":
    try:
        main()
    except (JevSetupError, ProviderFailure) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except (EOFError, KeyboardInterrupt):
        print("jev_setup_cancelled", file=sys.stderr)
        raise SystemExit(1) from None
