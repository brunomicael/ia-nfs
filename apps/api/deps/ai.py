"""FastAPI dependencies for the AI settings (overridable in tests)."""

from typing import Annotated

from fastapi import Depends

from core.ai.provider import ProviderFactory, anthropic_provider_factory
from core.config import Settings, get_settings
from core.security.credentials import (
    CredentialStore,
    MasterKeyError,
    make_credential_store,
)


class UnavailableStore:
    """Used when CREDENTIAL_MASTER_KEY is missing: any access explains what to configure."""

    def __init__(self, error: MasterKeyError) -> None:
        self._error = error

    def put(self, ref: str, secret: str) -> None:
        raise self._error

    def get(self, ref: str) -> str:
        raise self._error

    def delete(self, ref: str) -> None:
        raise self._error


def get_credential_store(settings: Annotated[Settings, Depends(get_settings)]) -> CredentialStore:
    try:
        return make_credential_store(
            settings.credential_master_key.get_secret_value(), settings.credentials_dir
        )
    except MasterKeyError as exc:
        return UnavailableStore(exc)


def get_provider_factory() -> ProviderFactory:
    return anthropic_provider_factory
