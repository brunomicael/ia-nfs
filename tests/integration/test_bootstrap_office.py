import pytest
from pytest import CaptureFixture, MonkeyPatch
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.tenancy import MultipleOfficesError, get_office
from database.models import Tenant, TenantSettings, User
from scripts import bootstrap_office as bo

CNPJ = "11222333000181"


def make_settings(**kw: object) -> Settings:
    base: dict[str, object] = dict(
        database_url="postgresql+psycopg://u:p@localhost/db",
        office_name="Escritório Teste",
        office_cnpj=CNPJ,
        office_gestor_name="Ana",
        office_gestor_email="ana@escritorio.com",
    )
    return Settings(_env_file=None, **{**base, **kw})  # type: ignore[arg-type]


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_first_run_creates_office_settings_and_gestor(session: Session) -> None:
    result = bo.bootstrap_office(session, make_settings(), "pw-123456")
    assert result.created_office and result.created_gestor
    assert (count(session, Tenant), count(session, TenantSettings), count(session, User)) == (
        1,
        1,
        1,
    )
    assert result.gestor.papel == "gestor" and result.gestor.hash_senha.startswith("$argon2")
    assert "pw-123456" not in result.gestor.hash_senha
    assert get_office(session).id == result.office.id


def test_tenant_settings_use_llm_defaults_and_no_key(session: Session) -> None:
    s = make_settings(llm_model_primary_default="modelo-a", llm_model_fallback_default="modelo-b",
                      llm_confidence_threshold=0.9)  # fmt: skip
    bo.bootstrap_office(session, s, "pw-123456")
    ts = session.scalars(select(TenantSettings)).one()
    assert (ts.llm_provider, ts.llm_model_primary, ts.llm_model_fallback) == (
        "anthropic", "modelo-a", "modelo-b",
    )  # fmt: skip
    assert float(ts.llm_confidence_threshold) == pytest.approx(0.9)
    assert ts.llm_api_key_ref is None and ts.llm_key_last4 is None


def test_second_run_is_idempotent_and_keeps_password(session: Session) -> None:
    first = bo.bootstrap_office(session, make_settings(), "pw-original")
    hash_before = first.gestor.hash_senha
    again = bo.bootstrap_office(session, make_settings(), "outra-senha")
    assert not again.created_office and not again.created_gestor
    assert again.gestor.hash_senha == hash_before
    assert (count(session, Tenant), count(session, TenantSettings), count(session, User)) == (
        1,
        1,
        1,
    )


def test_different_cnpj_is_refused(session: Session) -> None:
    bo.bootstrap_office(session, make_settings(), "pw-123456")
    with pytest.raises(bo.OfficeConfigError):
        bo.bootstrap_office(session, make_settings(office_cnpj="11444777000161"), "pw")
    assert count(session, Tenant) == 1


def test_two_existing_offices_abort(session: Session) -> None:
    session.add_all([Tenant(nome="A", cnpj=CNPJ), Tenant(nome="B", cnpj="11444777000161")])
    session.flush()
    with pytest.raises(MultipleOfficesError):
        bo.bootstrap_office(session, make_settings(), "pw")


def test_missing_variables_raise(session: Session) -> None:
    with pytest.raises(bo.OfficeConfigError):
        bo.bootstrap_office(session, make_settings(office_name=""), "pw")
    assert count(session, Tenant) == 0


def test_invalid_cnpj_never_reaches_database() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        make_settings(office_cnpj="11.222.333/0001-82")


def run_main(engine: Engine, monkeypatch: MonkeyPatch, **env: str) -> None:
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    try:
        bo.main()
    finally:
        get_settings.cache_clear()


def test_main_skips_without_office_variables(
    engine: Engine, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    run_main(engine, monkeypatch)
    assert "skipping" in capsys.readouterr().out
    with Session(engine) as s:
        assert count(s, Tenant) == 0


def test_main_generates_password_once_and_never_stores_it(
    engine: Engine, monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    env = dict(OFFICE_NAME="Escritório", OFFICE_CNPJ=CNPJ, OFFICE_GESTOR_EMAIL="ana@x.com")
    run_main(engine, monkeypatch, **env)
    out = capsys.readouterr().out
    assert "shown only once" in out
    password = out.split("only once): ")[1].strip()
    with Session(engine) as s:
        user = s.scalars(select(User)).one()
        assert password not in user.hash_senha and user.hash_senha.startswith("$argon2")
    run_main(engine, monkeypatch, **env)  # second run: no new password printed
    assert "shown only once" not in capsys.readouterr().out


def test_main_exits_nonzero_on_conflicting_office(engine: Engine, monkeypatch: MonkeyPatch) -> None:
    env = dict(OFFICE_NAME="E", OFFICE_CNPJ=CNPJ, OFFICE_GESTOR_EMAIL="ana@x.com")
    run_main(engine, monkeypatch, **env)
    with pytest.raises(SystemExit) as exc:
        run_main(engine, monkeypatch, **{**env, "OFFICE_CNPJ": "11444777000161"})
    assert exc.value.code != 0
