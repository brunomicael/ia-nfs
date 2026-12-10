"""Application settings loaded from environment variables (and an optional .env file)."""

import secrets
from functools import lru_cache
from typing import Any

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_NFSE_AMBIENTE = "producao_restrita"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    auto_replies_enabled: bool = False  # master switch of the automatic menu (CLAUDE.md rule 1)
    procuration_stale_days: int = 90  # verification older than this raises an alert
    database_url: SecretStr
    session_secret: SecretStr = SecretStr("")
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_template_documento_pronto: str = ""
    whatsapp_template_language: str = "pt_BR"
    whatsapp_api_version: str = "v21.0"
    whatsapp_send_timeout_seconds: float = 10.0
    manager_notify_phone: str = ""

    llm_provider_default: str = "anthropic"
    llm_model_primary_default: str = "claude-haiku-5-5"
    llm_model_fallback_default: str = "claude-sonnet-5-5"
    llm_confidence_threshold: float = 0.80
    anthropic_api_key_dev: SecretStr = SecretStr("")
    stt_enabled: bool = False

    # Single test office (all optional: without them the bootstrap is skipped)
    office_name: str = ""
    office_cnpj: str = ""
    office_gestor_name: str = "Gestor"
    office_gestor_email: str = ""
    office_gestor_password: SecretStr = SecretStr("")

    # AI / secrets vault (step 4)
    credential_master_key: SecretStr = SecretStr("")
    credentials_dir: str = "/data/credentials"
    ai_group_window_seconds: int = 20
    breaker_enabled: bool = True  # circuit breaker around the AI provider (per office)
    breaker_failure_threshold: int = 5  # provider failures inside the window that open it
    breaker_window_seconds: float = 60.0
    breaker_cooldown_seconds: float = 30.0  # open time before one trial call is allowed
    fault_injection_rate: float = 0.0  # tests/experiments only; refused outside dev/test
    fault_injection_seed: int = 0
    llm_max_tokens: int = 4096

    nfse_ambiente: str = ALLOWED_NFSE_AMBIENTE
    nfse_base_url: str = ""
    nfse_xsd_version: str = "1.01"
    certs_dir: str = "/run/secrets/certs"

    danfse_url: str = ""
    danfse_timeout_seconds: float = 30.0
    rtc_simples_url: str = ""
    rtc_simples_profile: str = "offline"
    rtc_timeout_seconds: float = 5.0
    storage_dir: str = "/data/documents"

    @field_validator("nfse_ambiente")
    @classmethod
    def _only_restricted_environment(cls, value: str) -> str:
        if value != ALLOWED_NFSE_AMBIENTE:
            raise ValueError(
                f"NFSE_AMBIENTE must be '{ALLOWED_NFSE_AMBIENTE}' in the MVP (got '{value}')"
            )
        return value

    @field_validator("nfse_base_url")
    @classmethod
    def _base_url_is_restricted(cls, value: str) -> str:
        """Empty is allowed (emission stays blocked). National production hosts never are."""
        from urllib.parse import urlparse

        url = value.strip()
        if not url:
            return ""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("NFSE_BASE_URL deve ser uma URL http(s) válida")
        host = parsed.hostname.lower()
        if host.endswith("nfse.gov.br") and "producaorestrita" not in host:
            raise ValueError(
                "NFSE_BASE_URL aponta para um host de produção da NFS-e; "
                "o MVP só opera em Produção Restrita"
            )
        return url.rstrip("/")

    @field_validator("nfse_xsd_version", mode="before")
    @classmethod
    def _xsd_version_available(cls, value: object) -> str:
        from pathlib import Path

        version = str(value or "").strip() or "1.01"
        root = Path(__file__).resolve().parents[1] / "resources" / "nfse" / "xsd" / version
        if not root.is_dir():
            raise ValueError(f"NFSE_XSD_VERSION '{version}' não existe em resources/nfse/xsd/")
        return version

    @field_validator("office_cnpj")
    @classmethod
    def _office_cnpj_valid(cls, value: str) -> str:
        from modules.clients.validation import normalize_cnpj

        return normalize_cnpj(value) if value.strip() else ""

    @field_validator("office_gestor_email")
    @classmethod
    def _office_email_valid(cls, value: str) -> str:
        email = value.strip().lower()
        if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
            raise ValueError("OFFICE_GESTOR_EMAIL must be a valid e-mail")
        return email

    @model_validator(mode="after")
    def _fault_injection_only_in_dev(self) -> "Settings":
        from core.ai.faults import ensure_allowed

        if not 0.0 <= self.fault_injection_rate <= 1.0:
            raise ValueError("FAULT_INJECTION_RATE deve estar entre 0 e 1")
        ensure_allowed(self.app_env, self.fault_injection_rate)
        return self

    @model_validator(mode="after")
    def _session_secret_required_outside_dev(self) -> "Settings":
        if self.session_secret.get_secret_value():
            return self
        if self.app_env != "dev":
            raise ValueError("SESSION_SECRET is required when APP_ENV is not 'dev'")
        # dev only: ephemeral secret, sessions do not survive a restart
        self.session_secret = SecretStr(secrets.token_urlsafe(32))
        return self

    def safe_summary(self) -> dict[str, Any]:
        """Settings for logging: secrets are masked, database credentials are dropped."""
        summary: dict[str, Any] = {}
        for name, value in self.model_dump().items():
            if isinstance(value, SecretStr):
                summary[name] = "***" if value.get_secret_value() else ""
            else:
                summary[name] = value
        return summary


@lru_cache
def get_settings() -> Settings:
    return Settings()
