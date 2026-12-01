from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.config import Settings
from core.tenancy import get_office
from database.models import Client, ClientContact, InvoiceProfile, Tenant, User
from scripts.seed import GESTOR_EMAIL, run

SETTINGS = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@localhost/db")


def counts(s: Session) -> tuple[int, ...]:
    return tuple(
        s.scalar(select(func.count()).select_from(m)) or 0
        for m in (Tenant, User, Client, ClientContact, InvoiceProfile)
    )


def test_seed_is_idempotent_with_a_single_office(session: Session) -> None:
    run(session, "pw-teste-123", settings=SETTINGS)
    first = counts(session)
    assert first[:3] == (1, 2, 5)
    assert first[3] == 5 and first[4] >= 5
    run(session, "outra-senha", settings=SETTINGS)
    assert counts(session) == first
    assert get_office(session).nome == "Escritório Demo"  # exactly one office


def test_seed_users_have_hashed_passwords(session: Session) -> None:
    run(session, "pw-teste-123", settings=SETTINGS)
    user = session.scalar(select(User).where(User.email == GESTOR_EMAIL))
    assert user and user.papel == "gestor" and user.hash_senha.startswith("$argon2")
    assert "pw-teste-123" not in user.hash_senha


def test_seed_uses_configured_office(session: Session) -> None:
    custom = SETTINGS.model_copy(
        update={
            "office_name": "Contabilidade Real",
            "office_cnpj": "11222333000181",
            "office_gestor_email": "dono@real.com",
        }
    )
    run(session, "pw-teste-123", settings=custom)
    assert get_office(session).nome == "Contabilidade Real"
    assert session.scalar(select(User).where(User.email == "dono@real.com"))


def test_seed_contact_phone_goes_to_first_client(session: Session) -> None:
    run(session, "pw", settings=SETTINGS, contact_phone="(31) 98888-7777")
    contact = session.scalar(
        select(ClientContact).where(ClientContact.telefone_e164 == "+5531988887777")
    )
    assert contact and contact.autorizado_a_solicitar
    client = session.get(Client, contact.client_id)
    assert client and client.razao_social == "Pinturas Silva Ltda"
    run(session, "pw", settings=SETTINGS, contact_phone="(31) 98888-7777")
    assert counts(session)[3] == 5


def test_seed_fills_fictitious_preview_data_for_the_first_client(session: Session) -> None:
    from datetime import date

    from database.models import AuditLog, SnAliquotaEfetiva

    run(session, "pw", settings=SETTINGS, today=date(2027, 1, 20))
    client = session.scalar(select(Client).where(Client.razao_social == "Pinturas Silva Ltda"))
    assert client is not None and client.opcao_ibs_cbs == "no_das"
    profile = session.scalar(select(InvoiceProfile).where(InvoiceProfile.client_id == client.id))
    assert profile and (profile.c_ativ_sn, profile.c_class_trib) == ("07", "000001")
    [rates] = session.scalars(select(SnAliquotaEfetiva)).all()
    assert rates.client_id == client.id and rates.competencia == date(2027, 1, 1)
    assert rates.anexos["III"]["pCBSSN"] == "2.3874"
    flag = session.scalars(select(AuditLog).where(AuditLog.acao == "seed_dados_ficticios")).one()
    assert (flag.detalhes or {})["ficticio"] is True
    run(session, "pw", settings=SETTINGS, today=date(2027, 1, 25))  # idempotent within the month
    assert len(session.scalars(select(SnAliquotaEfetiva)).all()) == 1
    assert (
        len(session.scalars(select(AuditLog).where(AuditLog.acao == "seed_dados_ficticios")).all())
        == 1
    )


def test_seed_procurations_and_sources_are_idempotent_and_varied(session: Session) -> None:
    from datetime import date

    from database.models import ClientProcuration, OfficialSourceCheck
    from modules.procuration.service import effective_situacao

    run(session, "pw", settings=SETTINGS)
    run(session, "pw", settings=SETTINGS)
    rows = session.scalars(select(ClientProcuration)).all()
    assert len(rows) == 3
    states = sorted(effective_situacao(r, date.today()) for r in rows)
    assert states == ["ativa", "expirada", "pendente"]
    sources = session.scalars(select(OfficialSourceCheck)).all()
    assert len(sources) == 4 and all(r.verificado_em is None for r in sources)
