"""Application configuration.

Every configurable value flows through :class:`Settings`. This module is
Phase 0 property: new variables are an escalation, not an edit (AGENTS.md).
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Core -----------------------------------------------------------
    database_url: str = "sqlite:///./dev.db"
    app_base_url: str = "http://localhost:8000"

    # Swagger UI at /docs. Default-closed: a deployment that was not derived
    # from deploy/app.env.example — a container run by hand, a second
    # instance, anything that inherits only the defaults — should not publish
    # an interactive client against its own API because nobody said not to.
    # Development opts in with DOCS_ENABLED=true.
    #
    # /api/v1/openapi.json is unaffected and served either way: publishing the
    # schema is a v1 requirement. This flag governs the UI, not the contract.
    docs_enabled: bool = False

    # --- GitHub OAuth ---------------------------------------------------
    github_client_id: str = ""
    github_client_secret: SecretStr = SecretStr("")
    github_redirect_uri: str = "http://localhost:8000/api/v1/auth/github/callback"

    # Comma-separated numeric GitHub user IDs. An empty list denies
    # everyone: sign-in is allow-list only in v1 (PLAN decision 1).
    allowed_github_ids: Annotated[list[int], NoDecode] = []

    # --- Sessions and CSRF ----------------------------------------------
    # Random per process by default so a dev instance is never signed with
    # a published value; production MUST set SESSION_SECRET explicitly or
    # sessions and CSRF tokens are invalidated on every restart.
    session_secret: SecretStr = Field(default_factory=lambda: SecretStr(secrets.token_urlsafe(48)))
    session_ttl_days: int = Field(default=14, ge=1)
    session_cookie_name: str = "session"
    csrf_cookie_name: str = "csrftoken"
    csrf_header_name: str = "X-CSRF-Token"

    # `Secure` on the session, CSRF, and OAuth-state cookies. True in
    # every deployment — the PRD requires it and the reverse proxy
    # terminates TLS.
    #
    # The escape hatch exists for one narrow case: development against a
    # host that is not `localhost`, over plain http. Browsers exempt
    # localhost from the Secure rule, so ordinary local work needs
    # nothing here; a colleague testing against http://dev-box.lan does,
    # and without this the browser silently drops every cookie and
    # sign-in looks broken rather than misconfigured. Setting it false on
    # anything reachable from a network hands the session cookie to
    # anyone on the path.
    cookie_secure: bool = True

    # --- Feed retention and source refresh ------------------------------
    feed_retention_days: int = Field(default=90, ge=1)
    source_refresh_enabled: bool = True
    source_default_refresh_minutes: int = Field(default=30, ge=1)
    source_fetch_timeout_seconds: float = Field(default=10.0, gt=0)
    source_fetch_max_bytes: int = Field(default=5_242_880, gt=0)
    source_fetch_max_redirects: int = Field(default=3, ge=0)
    source_fetch_user_agent: str = "DevNewsDashboard/0.1 (self-hosted feed aggregator)"

    # --- Web Push -------------------------------------------------------
    # The VAPID private key: a P-256 key as base64url, the raw 32-byte form
    # or DER, which is what `sre-tab generate-vapid-key` prints. Empty
    # leaves push off: the settings screen says so and the digest job is
    # never scheduled. The public half is derived from it, never set
    # separately, so the two cannot disagree. Rotating it strands every
    # existing subscription — push services refuse a key the subscription
    # was not made with, and the sender deletes a subscription on that
    # refusal, so each device has to turn notifications on again.
    vapid_private_key: SecretStr = SecretStr("")
    # The VAPID `sub` claim: how a push service reaches the operator about
    # abuse. A `mailto:` address or a bare `https://host`; empty means the
    # https host of APP_BASE_URL, with any port or path dropped.
    vapid_subject: str = ""
    # The least time between two digest notifications to one person. A
    # digest says how many new items match their feed; it never sends one
    # per item, so this is the whole of the noise control.
    push_digest_interval_minutes: int = Field(default=240, ge=15)

    # --- Logging --------------------------------------------------------
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator("allowed_github_ids", mode="before")
    @classmethod
    def _split_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [int(part) for part in value.split(",") if part.strip()]
        return value

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_private_key.get_secret_value())

    @property
    def vapid_claim_subject(self) -> str:
        """VAPID_SUBJECT, else ``https://<host>`` from APP_BASE_URL.

        py-vapid takes only ``mailto:`` or a bare https origin with no port,
        path, or trailing slash, so APP_BASE_URL is reduced to its host.
        Empty when it is not https: there is then no usable default, and
        push stays off until VAPID_SUBJECT is set.
        """
        if self.vapid_subject:
            return self.vapid_subject.strip()
        base = urlsplit(self.app_base_url)
        if base.scheme != "https" or not base.hostname:
            return ""
        return f"https://{base.hostname}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
