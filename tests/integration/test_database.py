import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.base import Base
from database.models import (
    Approval,
    Client,
    ClientContact,
    Conversation,
    Message,
    NfseDraft,
    ServiceRequest,
    Tenant,
    User,
)
from tests.integration.conftest import alembic_config

EXPECTED_TABLES = {
    "tenants", "tenant_settings", "llm_calls", "users", "clients", "client_contacts",
    "invoice_profiles", "client_credentials", "conversations", "messages",
    "service_requests", "nfse_drafts", "tax_calculations", "documents", "approvals",
    "audit_logs", "dps_sequences", "nfse_emissions", "sn_aliquotas_efetivas",
    "client_procurations", "official_source_checks", "conversation_flows", "ai_rollouts",
}  # fmt: skip


def make_tenant(session: Session) -> Tenant:
    tenant = Tenant(nome="Escritório Teste", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    return tenant


def test_migration_upgrade_and_downgrade(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    assert EXPECTED_TABLES <= set(inspect(engine).get_table_names())
    command.downgrade(cfg, "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    engine.dispose()


def test_models_cover_expected_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_every_table_has_standard_columns(engine: object) -> None:
    for name, table in Base.metadata.tables.items():
        cols = {c.name for c in table.columns}
        assert {"id", "tenant_id", "created_at", "updated_at"} <= cols, name
        assert not table.c.tenant_id.nullable, name


def test_standard_columns_filled_in_utc(session: Session) -> None:
    tenant = make_tenant(session)
    session.commit()
    session.refresh(tenant)
    assert tenant.tenant_id == tenant.id
    assert tenant.created_at.utcoffset() == timedelta(0)
    assert abs(datetime.now(UTC) - tenant.created_at) < timedelta(minutes=1)


def test_invalid_papel_rejected(session: Session) -> None:
    tenant = make_tenant(session)
    session.add(User(tenant_id=tenant.id, nome="x", email="x@x.com", hash_senha="h", papel="admin"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_other_closed_domains_rejected(session: Session) -> None:
    tenant = make_tenant(session)
    session.add(
        Client(
            tenant_id=tenant.id, cnpj="1", razao_social="r", regime_tributario="simples_nacional",
            municipio_ibge="3106200", uf="MG", opcao_ibs_cbs="talvez",
        )
    )  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()


def test_decimal_round_trip(session: Session) -> None:
    tenant = make_tenant(session)
    req = ServiceRequest(tenant_id=tenant.id)
    session.add(req)
    session.flush()
    draft = NfseDraft(tenant_id=tenant.id, request_id=req.id, valor=Decimal("1500.10"))
    session.add(draft)
    session.commit()
    session.expire_all()
    loaded = session.get(NfseDraft, draft.id)
    assert loaded is not None
    assert loaded.valor == Decimal("1500.10")
    assert isinstance(loaded.valor, Decimal)


def _conversation(session: Session, tenant: Tenant) -> Conversation:
    conv = Conversation(tenant_id=tenant.id, telefone="+5531999999999")
    session.add(conv)
    session.flush()
    return conv


def test_duplicate_wa_message_id_rejected(session: Session) -> None:
    tenant = make_tenant(session)
    conv = _conversation(session, tenant)
    for _ in range(2):
        session.add(
            Message(
                tenant_id=tenant.id, conversation_id=conv.id, wa_message_id="wamid.ABC",
                direcao="in", tipo="text",
            )
        )  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()


def test_non_e164_phone_rejected(session: Session) -> None:
    tenant = make_tenant(session)
    session.add(Conversation(tenant_id=tenant.id, telefone="(31) 99999-9999"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_contact_requires_e164(session: Session) -> None:
    tenant = make_tenant(session)
    client = Client(
        tenant_id=tenant.id, cnpj="1", razao_social="r", regime_tributario="simples_nacional",
        municipio_ibge="3106200", uf="MG",
    )  # fmt: skip
    session.add(client)
    session.flush()
    session.add(ClientContact(tenant_id=tenant.id, client_id=client.id, telefone_e164="123"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_approval_action_domain(session: Session) -> None:
    tenant = make_tenant(session)
    user = User(tenant_id=tenant.id, nome="g", email="g@x.com", hash_senha="h", papel="gestor")
    req = ServiceRequest(tenant_id=tenant.id)
    session.add_all([user, req])
    session.flush()
    session.add(
        Approval(
            tenant_id=tenant.id, request_id=req.id, user_id=user.id, acao="bogus",
            payload_snapshot={},
        )
    )  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()


def test_uuid_primary_keys(session: Session) -> None:
    tenant = make_tenant(session)
    assert isinstance(tenant.id, uuid.UUID)


def _client(tenant: Tenant, cnpj: str = "11222333000181") -> Client:
    return Client(
        tenant_id=tenant.id, cnpj=cnpj, razao_social="r", regime_tributario="simples_nacional",
        municipio_ibge="3106200", uf="MG",
    )  # fmt: skip


def test_unique_cnpj_per_tenant(session: Session) -> None:
    tenant = make_tenant(session)
    session.add_all([_client(tenant), _client(tenant)])
    with pytest.raises(IntegrityError):
        session.flush()


def test_unique_phone_per_tenant(session: Session) -> None:
    tenant = make_tenant(session)
    a, b = _client(tenant), _client(tenant, cnpj="22333444000181")
    session.add_all([a, b])
    session.flush()
    for c in (a, b):
        session.add(
            ClientContact(tenant_id=tenant.id, client_id=c.id, telefone_e164="+5531999999999")
        )
    with pytest.raises(IntegrityError):
        session.flush()


def test_downgrade_one_step_removes_unique_constraints(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001")
    engine = create_engine(empty_db_url)
    names = {u["name"] for u in inspect(engine).get_unique_constraints("clients")}
    assert "uq_clients_tenant_cnpj" not in names
    engine.dispose()


def test_message_delivery_status_domain(session: Session) -> None:
    tenant = make_tenant(session)
    conv = _conversation(session, tenant)
    ok = Message(tenant_id=tenant.id, conversation_id=conv.id, wa_message_id="wamid.OK",
                 direcao="out", tipo="text", delivery_status="delivered")  # fmt: skip
    session.add(ok)
    session.flush()
    session.add(
        Message(
            tenant_id=tenant.id,
            conversation_id=conv.id,
            wa_message_id="wamid.BAD",
            direcao="out",
            tipo="text",
            delivery_status="desconhecido",
        )  # fmt: skip
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_downgrade_removes_delivery_columns(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002")
    engine = create_engine(empty_db_url)
    cols = {c["name"] for c in inspect(engine).get_columns("messages")}
    assert "delivery_status" not in cols and "delivery_status_at" not in cols
    engine.dispose()


def test_migration_0009_adds_and_removes_llm_call_versions(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    cols = {c["name"]: c for c in inspect(engine).get_columns("llm_calls")}
    assert cols["prompt_version"]["nullable"] and cols["model_id"]["nullable"]
    command.downgrade(cfg, "0008")
    cols_after = {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    assert "prompt_version" not in cols_after and "model_id" not in cols_after
    command.upgrade(cfg, "head")  # re-applies cleanly
    engine.dispose()


def test_dps_sequence_is_unique_per_client_and_series(session: Session) -> None:
    from database.models import DpsSequence

    tenant = make_tenant(session)
    client = _client(tenant)
    session.add(client)
    session.flush()
    session.add(DpsSequence(tenant_id=tenant.id, client_id=client.id, serie="1", ultimo_numero=0))
    session.flush()
    session.add(DpsSequence(tenant_id=tenant.id, client_id=client.id, serie="2", ultimo_numero=0))
    session.flush()  # another series for the same client is fine
    session.add(DpsSequence(tenant_id=tenant.id, client_id=client.id, serie="1", ultimo_numero=5))
    with pytest.raises(IntegrityError):
        session.flush()


def test_draft_has_dps_numbering_columns(session: Session) -> None:
    tenant = make_tenant(session)
    req = ServiceRequest(tenant_id=tenant.id)
    session.add(req)
    session.flush()
    draft = NfseDraft(tenant_id=tenant.id, request_id=req.id, valor=Decimal("1.00"),
                      dps_serie="1", dps_numero=42)  # fmt: skip
    session.add(draft)
    session.commit()
    session.refresh(draft)
    assert (draft.dps_serie, draft.dps_numero) == ("1", 42)


def test_old_dps_downgrade_target_still_works_with_emissions_table(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    assert "nfse_emissions" in inspect(engine).get_table_names()
    command.downgrade(cfg, "0004")
    assert "nfse_emissions" not in inspect(engine).get_table_names()
    assert "dps_sequences" in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    assert "nfse_emissions" in inspect(engine).get_table_names()
    engine.dispose()


def test_emission_situacao_domain_and_defaults(session: Session) -> None:
    from database.models import NfseEmission

    tenant = make_tenant(session)
    req = ServiceRequest(tenant_id=tenant.id)
    session.add(req)
    session.flush()
    ok = NfseEmission(tenant_id=tenant.id, request_id=req.id, draft_versao=1,
                      dps_id="D" * 45, situacao="sending", tentativas=0, erros=[])  # fmt: skip
    session.add(ok)
    session.flush()
    ok.erros = [{"codigo": "E1", "descricao": "x", "complemento": None}]
    ok.situacao = "rejected"
    session.flush()
    session.add(NfseEmission(tenant_id=tenant.id, request_id=req.id, draft_versao=1,
                             dps_id="D" * 45, situacao="done", tentativas=0, erros=[]))  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()


def test_dps_migration_downgrade_removes_the_new_objects(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    assert "dps_sequences" in inspect(engine).get_table_names()
    command.downgrade(cfg, "0003")
    assert "nfse_emissions" not in inspect(engine).get_table_names()
    assert "dps_sequences" not in inspect(engine).get_table_names()
    cols = {c["name"] for c in inspect(engine).get_columns("nfse_drafts")}
    assert "dps_numero" not in cols and "dps_serie" not in cols
    engine.dispose()


def test_rtc_preview_inputs_migration_up_and_down(empty_db_url: str) -> None:
    cfg = alembic_config(empty_db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(empty_db_url)
    cols = {c["name"] for c in inspect(engine).get_columns("invoice_profiles")}
    assert {"c_ativ_sn", "c_class_trib"} <= cols
    assert "sn_aliquotas_efetivas" in inspect(engine).get_table_names()
    command.downgrade(cfg, "0005")
    cols = {c["name"] for c in inspect(engine).get_columns("invoice_profiles")}
    assert "c_ativ_sn" not in cols and "c_class_trib" not in cols
    assert "sn_aliquotas_efetivas" not in inspect(engine).get_table_names()
    assert "nfse_emissions" in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    engine.dispose()


def test_sn_rates_are_unique_per_client_and_month(session: Session) -> None:
    from datetime import date

    from database.models import Client, SnAliquotaEfetiva

    tenant = make_tenant(session)
    client = Client(tenant_id=tenant.id, cnpj="11444777000161", razao_social="C",
                    regime_tributario="simples_nacional", municipio_ibge="3106200",
                    uf="MG")  # fmt: skip
    session.add(client)
    session.flush()

    def rates(day: int = 1) -> SnAliquotaEfetiva:
        return SnAliquotaEfetiva(tenant_id=tenant.id, client_id=client.id,
                                 competencia=date(2026, 11, day), anexos={"III": {}})  # fmt: skip

    session.add(rates())
    session.flush()
    session.add(rates())
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_sn_rates_competencia_is_the_first_day(session: Session) -> None:
    from datetime import date

    from database.models import Client, SnAliquotaEfetiva

    tenant = make_tenant(session)
    client = Client(tenant_id=tenant.id, cnpj="11444777000161", razao_social="C",
                    regime_tributario="simples_nacional", municipio_ibge="3106200",
                    uf="MG")  # fmt: skip
    session.add(client)
    session.flush()
    session.add(SnAliquotaEfetiva(tenant_id=tenant.id, client_id=client.id,
                                  competencia=date(2026, 11, 15), anexos={}))  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_procuration_constraints(session: Session) -> None:
    from database.models import ClientProcuration

    tenant = make_tenant(session)
    client = Client(
        tenant_id=tenant.id,
        cnpj="11222333000181",
        razao_social="C",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
    )
    session.add(client)
    session.flush()
    session.add(ClientProcuration(tenant_id=tenant.id, client_id=client.id, situacao="inventada"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    tenant = make_tenant(session)
    client = Client(
        tenant_id=tenant.id,
        cnpj="11222333000181",
        razao_social="C",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
    )
    session.add(client)
    session.flush()
    session.add(ClientProcuration(tenant_id=tenant.id, client_id=client.id, situacao="ativa"))
    session.flush()
    session.add(ClientProcuration(tenant_id=tenant.id, client_id=client.id, situacao="ativa"))
    with pytest.raises(IntegrityError):  # one procuration per client
        session.flush()


def test_one_active_flow_per_conversation(session: Session) -> None:
    from database.models import Conversation, ConversationFlow

    tenant = make_tenant(session)
    client = Client(
        tenant_id=tenant.id, cnpj="11222333000181", razao_social="C",
        regime_tributario="simples_nacional", municipio_ibge="3106200", uf="MG",
    )  # fmt: skip
    conversation = Conversation(tenant_id=tenant.id, telefone="+5531999990001")
    session.add_all([client, conversation])
    session.flush()
    expires = datetime.now(UTC) + timedelta(minutes=30)

    def flow(situacao: str) -> ConversationFlow:
        return ConversationFlow(
            tenant_id=tenant.id, conversation_id=conversation.id, client_id=client.id,
            expira_em=expires, situacao=situacao,
        )  # fmt: skip

    session.add_all([flow("concluido"), flow("expirado"), flow("ativo")])
    session.flush()  # inactive rows may repeat
    session.add(flow("ativo"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    session.add(flow("inventado"))
    with pytest.raises(IntegrityError):
        session.flush()
