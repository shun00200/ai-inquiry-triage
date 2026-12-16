from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr
    api_auth_token: SecretStr
    classifier_mode: Literal["mock", "jev"] = "mock"
    allow_jev_egress: bool = False
    jev_synthetic_only_ack: bool = False
    typesafe_api_key: SecretStr = SecretStr("")
    jev_model: str = "jev-1.14.0"
    review_threshold: float = Field(default=0.80, ge=0, le=1, allow_inf_nan=False)

    @field_validator("database_url")
    @classmethod
    def postgres_only(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            valid = url.drivername == "postgresql+psycopg" and bool(url.database)
        except Exception:
            valid = False
        if not valid:
            raise ValueError("A postgresql+psycopg database URL is required")
        return value

    @field_validator("api_auth_token")
    @classmethod
    def token_strength(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value()
        if len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
            raise ValueError(
                "API authentication requires at least 32 non-whitespace ASCII characters"
            )
        return value
