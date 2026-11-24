import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.keys import api_key_ref
from core.ai.provider import (
    API_ERROR,
    AUTH_ERROR,
    FakeLLMProvider,
    ProviderCall,
    ProviderFactory,
    ok_call,
)
from core.ai.schemas import Extraction
from core.config import Settings
from core.security.credentials import InMemoryCredentialStore
from database.models import (
    AuditLog,
    Client,
    ClientContact,
    InvoiceProfile,
    LlmCall,
    Message,
    NfseDraft,
    ServiceRequest,
    Tenant,
    TenantSettings,
)
from modules.nfse.xsd_validator import validate_dps
from modules.requests.analysis import analyze_request
from modules.requests.intake import process_inbound_message
from modules.whatsapp.ingestion import record_inbound
from modules.whatsapp.parser import InboundMessage

PHONE = "+5531999999999"
SETTINGS = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
LATER = datetime.now(UTC) + timedelta(minutes=5)  # past the grouping window
CLIENT_CNPJ = "11444777000161"
CPF = "529.982.247-25"


def extraction(**kw: Any) -> Extraction:
    base: dict[str, Any] = dict(
        intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint="pintura",
        amount="1500.00", description_extra=None, tomador={"nome": None}, competence=None,
        missing_fields=[], confidence=0.93, summary_for_manager="Pedido de NFS-e de pintura",
    )  # fmt: skip
    return Extraction.model_validate({**base, **kw})


class Env:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.tenant = Tenant(nome="E", cnpj="11222333000181")
        session.add(self.tenant)
        session.flush()
        self.store = InMemoryCredentialStore()
        self.settings_row = TenantSettings(
            tenant_id=self.tenant.id, llm_provider="anthropic", llm_model_primary="haiku-x",
            llm_model_fallback="sonnet-x", llm_fallback_enabled=True,
            llm_confidence_threshold=Decimal("0.80"),
            llm_api_key_ref=api_key_ref(self.tenant.id), llm_key_last4="1234",
        )  # fmt: skip
        session.add(self.settings_row)
        self.store.put(api_key_ref(self.tenant.id), "sk-ant-api03-chave-de-teste-1234")
        self.client = Client(
            tenant_id=self.tenant.id,
            cnpj=CLIENT_CNPJ,
            razao_social="Pinturas Silva Ltda",
            regime_tributario="simples_nacional",
            municipio_ibge="3106200",
            uf="MG",
        )
        session.add(self.client)
        session.flush()
        session.add(ClientContact(tenant_id=self.tenant.id, client_id=self.client.id,
                                  telefone_e164=PHONE, autorizado_a_solicitar=True))  # fmt: skip
        self.pintura = self.profile(
            "Serviço de pintura", ["pintura", "tinta"], "Serviço de pintura predial"
        )
        self.design = self.profile("Design gráfico", ["design", "logotipo"], "Serviço de design")
        session.flush()
        self.n = 0

    def profile(self, nome: str, kw: list[str], desc: str) -> InvoiceProfile:
        p = InvoiceProfile(tenant_id=self.tenant.id, client_id=self.client.id, nome=nome,
                           palavras_chave=kw, cod_servico_nacional="07.02.01",
                           descricao_padrao=desc, aliquota_iss=Decimal("2.5"))  # fmt: skip
        self.session.add(p)
        return p

    def message(self, text: str) -> ServiceRequest:
        self.n += 1
        msg = InboundMessage(f"wamid.{uuid.uuid4()}", PHONE, "text", text, None, None,
                             {"from": PHONE.removeprefix("+")})  # fmt: skip
        message, _ = record_inbound(self.session, self.tenant.id, msg)
        self.session.flush()
        request = process_inbound_message(self.session, message.id)
        assert request is not None
        return request

    def analyze(
        self, request: ServiceRequest, provider: FakeLLMProvider, now: datetime = LATER
    ) -> str:
        factory: ProviderFactory = lambda key: provider  # noqa: E731
        return analyze_request(self.session, request.id, provider_factory=factory,
                               store=self.store, settings=SETTINGS, now=now)  # fmt: skip


@pytest.fixture
def env(session: Session) -> Env:
    return Env(session)


def refresh(session: Session, request: ServiceRequest) -> ServiceRequest:
    session.refresh(request)
    return request


def test_complete_request_gets_a_draft_with_a_valid_dps_and_awaits_review(env: Env) -> None:
    req = env.message(
        "Bom dia, preciso de uma nota fiscal de R$ 1.500,00 referente ao serviço de pintura"
    )
    provider = FakeLLMProvider(
        [ok_call(extraction(service_profile_id=str(env.pintura.id)), 321, 54)]
    )
    assert env.analyze(req, provider) == "awaiting_review"
    refresh(env.session, req)
    assert (req.status, req.intent) == ("awaiting_review", "emitir_nota_fiscal")
    assert req.confidence == Decimal("0.930") and req.missing_fields == []
    assert req.review_notes == "Pedido de NFS-e de pintura"
    assert req.extracted and req.extracted["profile_id"] == str(env.pintura.id)
    assert req.extracted["parsed_amounts"] == ["1500.00"]
    draft = env.session.scalars(select(NfseDraft)).one()
    assert (draft.request_id, draft.profile_id, draft.versao) == (req.id, env.pintura.id, 1)
    assert draft.valor == Decimal("1500.00") and isinstance(draft.valor, Decimal)
    assert draft.dps_xml and draft.validation_errors == []
    assert validate_dps(draft.dps_xml) == [] and "<vServ>1500.00</vServ>" in draft.dps_xml
    assert (draft.dps_serie, draft.dps_numero) == ("1", 1)
    assert draft.descricao == "Serviço de pintura predial"
    assert draft.competencia is not None and draft.competencia.day == 1
    call = env.session.scalars(select(LlmCall)).one()
    assert (call.modelo, call.input_tokens, call.output_tokens, call.request_id) == (
        "haiku-x", 321, 54, req.id,
    )  # fmt: skip
    assert env.session.scalars(select(AuditLog).where(AuditLog.acao == "ai_decision")).one()


def test_profile_is_matched_by_keywords_when_the_model_gives_no_valid_id(env: Env) -> None:
    req = env.message("nota de R$ 1.500,00 de pintura")
    provider = FakeLLMProvider([ok_call(extraction(service_profile_id=str(uuid.uuid4())))])
    assert env.analyze(req, provider) == "awaiting_review"
    assert env.session.scalars(select(NfseDraft)).one().profile_id == env.pintura.id


def test_prompt_has_profile_ids_and_no_client_cnpj(env: Env) -> None:
    req = env.message("nota de R$ 1.500,00 de pintura")
    provider = FakeLLMProvider([ok_call(extraction())])
    env.analyze(req, provider)
    sent = provider.calls[0]
    assert str(env.pintura.id) in sent["user"] and "Pinturas Silva Ltda" in sent["user"]
    assert CLIENT_CNPJ not in sent["user"] and "11.444.777" not in sent["user"]
    assert (sent["model"], sent["effort"], sent["max_tokens"]) == ("haiku-x", "low", 4096)


def test_out_of_scope_intent_needs_a_human_and_creates_no_draft(env: Env) -> None:
    req = env.message("preciso da declaração de faturamento")
    provider = FakeLLMProvider([ok_call(extraction(intent="declaracao_faturamento", amount=None))])
    assert env.analyze(req, provider) == "needs_human"
    refresh(env.session, req)
    assert (req.status, req.intent) == ("needs_human", "declaracao_faturamento")
    assert env.session.scalars(select(NfseDraft)).all() == []


def test_missing_amount_awaits_info(env: Env) -> None:
    req = env.message("preciso de uma nota de pintura")
    provider = FakeLLMProvider([ok_call(extraction(amount=None, missing_fields=["amount"]))])
    assert env.analyze(req, provider) == "awaiting_info"
    refresh(env.session, req)
    assert req.status == "awaiting_info" and req.missing_fields == ["amount"]
    assert env.session.scalars(select(NfseDraft)).all() == []


def test_service_without_profile_needs_a_human(env: Env) -> None:
    req = env.message("preciso de uma nota de R$ 800,00 de consultoria jurídica")
    provider = FakeLLMProvider(
        [ok_call(extraction(amount="800.00", service_profile_hint="jurídica"))]
    )
    assert env.analyze(req, provider) == "needs_human"
    refresh(env.session, req)
    assert req.review_notes == "Serviço sem perfil cadastrado"
    assert env.session.scalars(select(NfseDraft)).all() == []


def test_amount_divergence_needs_a_human_with_an_alert(env: Env) -> None:
    req = env.message("nota de pintura de R$ 150,00")
    provider = FakeLLMProvider([ok_call(extraction(amount="1500.00"))])
    assert env.analyze(req, provider) == "needs_human"
    refresh(env.session, req)
    assert req.review_notes and "Divergência de valor" in req.review_notes
    assert req.extracted and req.extracted["alerts"]


def test_low_confidence_escalates_then_needs_a_human(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider(
        [ok_call(extraction(confidence=0.5)), ok_call(extraction(confidence=0.6))]
    )
    assert env.analyze(req, provider) == "needs_human"
    assert [c["model"] for c in provider.calls] == ["haiku-x", "sonnet-x"]
    refresh(env.session, req)
    assert req.review_notes and "Confiança baixa" in req.review_notes
    assert env.session.scalars(select(NfseDraft)).all() == []


def test_escalation_can_rescue_the_request(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider(
        [ok_call(extraction(confidence=0.5)), ok_call(extraction(confidence=0.95))]
    )
    assert env.analyze(req, provider) == "awaiting_review"
    assert len(env.session.scalars(select(LlmCall)).all()) == 2


class Exploding(FakeLLMProvider):
    def extract(self, **kwargs: Any) -> ProviderCall:  # pragma: no cover - must not run
        raise AssertionError("the AI must not be called")


def test_no_key_means_ai_not_configured_and_no_call(env: Env) -> None:
    env.settings_row.llm_api_key_ref = None
    req = env.message("nota de pintura de R$ 1.500,00")
    assert env.analyze(req, Exploding()) == "not_configured"
    refresh(env.session, req)
    assert (req.status, req.review_notes) == ("needs_human", "IA não configurada")
    assert env.session.scalars(select(LlmCall)).all() == []


def test_key_missing_from_the_vault_is_treated_as_not_configured(env: Env) -> None:
    env.store.delete(api_key_ref(env.tenant.id))
    req = env.message("nota de pintura de R$ 1.500,00")
    assert env.analyze(req, Exploding()) == "not_configured"


def test_rejected_key_needs_a_human_with_an_alert(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider([ProviderCall(AUTH_ERROR, "x", error="401")])
    assert env.analyze(req, provider) == "failed:auth"
    refresh(env.session, req)
    assert req.status == "needs_human" and req.review_notes == "Chave da IA recusada pela Anthropic"
    flagged = env.session.scalars(select(AuditLog).where(AuditLog.acao == "ai_flagged")).one()
    assert (flagged.detalhes or {})["alerta"] is True


def test_api_down_needs_a_human(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider([ProviderCall(API_ERROR, "x", error="500")])
    assert env.analyze(req, provider) == "failed:api"
    refresh(env.session, req)
    assert req.status == "needs_human" and "indisponível" in (req.review_notes or "")


def test_monthly_cap_blocks_the_call(env: Env) -> None:
    env.settings_row.llm_monthly_token_cap = 1000
    env.session.add(LlmCall(tenant_id=env.tenant.id, provider="anthropic", modelo="haiku-x",
                            input_tokens=900, output_tokens=200, status="ok"))  # fmt: skip
    req = env.message("nota de pintura de R$ 1.500,00")
    assert env.analyze(req, Exploding()) == "cap_reached"
    refresh(env.session, req)
    assert req.status == "needs_human" and "Limite mensal" in (req.review_notes or "")


def test_cpf_never_reaches_the_model_but_fills_the_draft(env: Env) -> None:
    req = env.message(f"nota de pintura de R$ 1.500,00 para João, CPF {CPF}")
    provider = FakeLLMProvider([ok_call(extraction(tomador={"nome": "João"}))])
    assert env.analyze(req, provider) == "awaiting_review"
    sent = provider.calls[0]["user"]
    assert CPF not in sent and "52998224725" not in sent and "[CPF]" in sent
    draft = env.session.scalars(select(NfseDraft)).one()
    assert draft.tomador == {"nome": "João", "documento": "52998224725", "tipo": "cpf"}


def test_competence_and_extra_description(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00 competência 2026-10")
    provider = FakeLLMProvider(
        [ok_call(extraction(competence="2026-10", description_extra="fachada"))]
    )
    env.analyze(req, provider)
    draft = env.session.scalars(select(NfseDraft)).one()
    assert (draft.competencia.year, draft.competencia.month) == (2026, 10)  # type: ignore[union-attr]
    assert draft.descricao == "Serviço de pintura predial — fachada"


def test_grouped_messages_go_together_and_history_gives_context(env: Env) -> None:
    old = env.message("mensagem antiga de contexto")
    old.status = "processing"  # an earlier, already handled request
    env.session.flush()
    env.message("Olá")
    req = env.message("quero nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider([ok_call(extraction())])
    env.analyze(req, provider)
    sent = provider.calls[0]["user"]
    current = sent.split("Mensagens do pedido atual:")[1]
    assert "> Olá" in current and "R$ 1.500,00" in current
    assert "mensagem antiga de contexto" in sent.split("Mensagens do pedido atual:")[0]


def test_job_is_idempotent_and_respects_the_quiet_period(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider([ok_call(extraction())])
    assert env.analyze(req, provider, now=datetime.now(UTC)) == "too_early"
    assert refresh(env.session, req).status == "received" and provider.calls == []
    assert env.analyze(req, provider) == "awaiting_review"
    assert env.analyze(req, provider) == "skipped"
    assert len(provider.calls) == 1
    assert len(env.session.scalars(select(NfseDraft)).all()) == 1


def test_audit_never_contains_the_key_or_the_raw_text(env: Env) -> None:
    req = env.message(f"nota de pintura de R$ 1.500,00 CPF {CPF}")
    env.analyze(req, FakeLLMProvider([ok_call(extraction())]))
    blob = json.dumps([a.detalhes for a in env.session.scalars(select(AuditLog))], default=str)
    assert "sk-ant" not in blob and CPF not in blob and "nota de pintura" not in blob
    msgs = env.session.scalars(select(Message)).all()
    assert msgs  # raw text stays only in messages, which the AI audit does not copy


def test_every_status_change_goes_through_the_state_machine_and_is_audited(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    env.analyze(req, FakeLLMProvider([ok_call(extraction())]))
    logs = env.session.scalars(
        select(AuditLog).where(
            AuditLog.acao == "state_transition", AuditLog.entidade_id == str(req.id)
        )
    )
    steps = sorted((d.detalhes["from"], d.detalhes["to"], d.actor) for d in logs)  # type: ignore[index]
    assert steps == [
        ("processing", "awaiting_review", "system"),
        ("received", "processing", "system"),
    ]


def test_flagging_for_the_manager_is_an_audited_transition(env: Env) -> None:
    env.settings_row.llm_api_key_ref = None
    req = env.message("nota de pintura de R$ 1.500,00")
    env.analyze(req, Exploding())
    steps = sorted(
        (d.detalhes["from"], d.detalhes["to"])  # type: ignore[index]
        for d in env.session.scalars(
            select(AuditLog).where(
                AuditLog.acao == "state_transition", AuditLog.entidade_id == str(req.id)
            )
        )
    )
    assert steps == [("processing", "needs_human"), ("received", "processing")]


def test_each_new_request_of_the_client_gets_the_next_dps_number(env: Env) -> None:
    for expected in (1, 2):
        req = env.message(f"nota de pintura de R$ 1.500,00 pedido {expected}")
        req.created_at = LATER  # keep them separate requests
        env.analyze(
            req, FakeLLMProvider([ok_call(extraction())]), now=LATER + timedelta(minutes=expected)
        )
        env.session.refresh(req)
    numbers = sorted(d.dps_numero or 0 for d in env.session.scalars(select(NfseDraft)))
    assert numbers == [1, 2]


def test_dps_with_problems_keeps_the_request_in_review_with_readable_errors(env: Env) -> None:
    env.pintura.cod_servico_nacional = "07.02"  # the registered profile is incomplete
    env.session.flush()
    req = env.message("nota de pintura de R$ 1.500,00")
    assert env.analyze(req, FakeLLMProvider([ok_call(extraction())])) == "awaiting_review"
    refresh(env.session, req)
    assert req.status == "awaiting_review"
    draft = env.session.scalars(select(NfseDraft)).one()
    assert draft.dps_xml is None
    assert any("6 dígitos" in e for e in draft.validation_errors)
    assert (draft.dps_serie, draft.dps_numero) == (None, None)  # no number burned on an invalid DPS


def test_the_dps_never_uses_fiscal_data_from_the_model(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    provider = FakeLLMProvider(
        [ok_call(extraction(description_extra="código 99.99.99 alíquota 9%"))]
    )
    env.analyze(req, provider)
    draft = env.session.scalars(select(NfseDraft)).one()
    assert draft.dps_xml is not None
    assert "<cTribNac>070201</cTribNac>" in draft.dps_xml  # from the profile
    assert "<pAliq>" not in draft.dps_xml  # Simples client: no rate in the DPS


def test_dps_build_is_audited(env: Env) -> None:
    req = env.message("nota de pintura de R$ 1.500,00")
    env.analyze(req, FakeLLMProvider([ok_call(extraction())]))
    log = env.session.scalars(select(AuditLog).where(AuditLog.acao == "dps_built")).one()
    assert (log.detalhes or {})["valida"] is True and (log.detalhes or {})["numero"] == 1
