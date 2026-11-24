import logging
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.config import Settings

DB = "postgresql+psycopg://u:p@localhost/db"


def make(**kw: object) -> Settings:
    return Settings(_env_file=None, **kw)  # type: ignore[arg-type]


def test_missing_database_url_names_the_variable() -> None:
    with pytest.raises(ValidationError) as exc:
        make()
    assert "database_url" in str(exc.value).lower()


def test_valid_configuration() -> None:
    s = make(database_url=DB)
    assert s.nfse_ambiente == "producao_restrita"
    assert s.rtc_timeout_seconds == 5.0


def test_reads_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", DB)
    assert make().database_url.get_secret_value() == DB


def test_producao_is_rejected() -> None:
    with pytest.raises(ValidationError) as exc:
        make(database_url=DB, nfse_ambiente="producao")
    assert "NFSE_AMBIENTE" in str(exc.value)


def test_producao_restrita_is_accepted() -> None:
    assert make(database_url=DB, nfse_ambiente="producao_restrita")


def test_summary_masks_secrets(caplog: pytest.LogCaptureFixture) -> None:
    s = make(
        database_url=DB,
        whatsapp_access_token="tok-123",
        whatsapp_app_secret="sec-456",
        anthropic_api_key_dev="sk-ant-789",
    )
    with caplog.at_level(logging.INFO):
        logging.getLogger("t").info("config: %s", s.safe_summary())
    text = caplog.text + repr(s) + str(s)
    for secret in ("tok-123", "sec-456", "sk-ant-789", "u:p@"):
        assert secret not in text


def test_no_production_nfse_url_in_source() -> None:
    """The MVP must not contain the production NFS-e URL anywhere in the code."""
    root = Path(__file__).resolve().parents[2]
    pattern = re.compile(r"(?<!producaorestrita\.)nfse\.gov\.br", re.IGNORECASE)
    offenders = []
    for pkg in ("apps", "core", "modules", "database"):
        for f in (root / pkg).rglob("*.py"):
            if pattern.search(f.read_text()):
                offenders.append(str(f))
    assert not offenders, offenders


def test_session_secret_generated_in_dev() -> None:
    s = make(database_url=DB)
    assert len(s.session_secret.get_secret_value()) >= 32


def test_session_secret_required_outside_dev() -> None:
    with pytest.raises(ValidationError) as exc:
        make(database_url=DB, app_env="prod")
    assert "SESSION_SECRET" in str(exc.value)
    assert make(database_url=DB, app_env="prod", session_secret="x" * 40)


def test_office_settings_optional_and_empty_by_default() -> None:
    s = make(database_url=DB)
    assert (s.office_name, s.office_cnpj, s.office_gestor_email) == ("", "", "")


def test_office_cnpj_normalized_and_validated() -> None:
    assert make(database_url=DB, office_cnpj="11.222.333/0001-81").office_cnpj == "11222333000181"
    with pytest.raises(ValidationError):
        make(database_url=DB, office_cnpj="11.222.333/0001-82")


def test_office_email_validated_and_lowercased() -> None:
    assert (
        make(database_url=DB, office_gestor_email=" Ana@X.com ").office_gestor_email == "ana@x.com"
    )
    with pytest.raises(ValidationError):
        make(database_url=DB, office_gestor_email="sem-arroba")


def test_office_password_is_masked() -> None:
    s = make(database_url=DB, office_gestor_password="segredo-xyz")
    assert "segredo-xyz" not in repr(s) + str(s.safe_summary())
