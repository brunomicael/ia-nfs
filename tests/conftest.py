import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep unit tests independent from a developer's local .env / environment."""
    import os

    for key in list(os.environ):
        if key.startswith(
            ("WHATSAPP_", "NFSE_", "ANTHROPIC_", "DANFSE_", "RTC_", "LLM_")
        ) or key in {"DATABASE_URL", "REDIS_URL", "APP_ENV"}:
            monkeypatch.delenv(key, raising=False)
