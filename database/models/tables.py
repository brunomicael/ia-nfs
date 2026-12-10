"""All MVP tables (CLAUDE.md section 7)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base, StandardColumns, check_in, register_tenant_listener

E164 = r"^\+[1-9][0-9]{7,14}$"

Money = Numeric(14, 2)
JSON = JSONB


class Tenant(StandardColumns, Base):
    __tablename__ = "tenants"
    nome: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str] = mapped_column(String(14))


register_tenant_listener(Tenant)


class TenantSettings(StandardColumns, Base):
    __tablename__ = "tenant_settings"
    llm_provider: Mapped[str] = mapped_column(String(30), default="anthropic")
    llm_api_key_ref: Mapped[str | None] = mapped_column(String(300))  # reference only
    llm_key_last4: Mapped[str | None] = mapped_column(String(4))
    llm_model_primary: Mapped[str | None] = mapped_column(String(100))
    llm_model_fallback: Mapped[str | None] = mapped_column(String(100))
    llm_fallback_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    llm_monthly_token_cap: Mapped[int | None] = mapped_column(BigInteger)
    llm_confidence_threshold: Mapped[Decimal] = mapped_column(
        Numeric(3, 2), default=Decimal("0.80")
    )
    auto_replies_enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class User(StandardColumns, Base):
    __tablename__ = "users"
    __table_args__ = (
        check_in("papel", ("gestor", "operador"), "ck_users_papel"),
        UniqueConstraint("email", name="uq_users_email"),
    )
    nome: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320))
    hash_senha: Mapped[str] = mapped_column(String(255))
    papel: Mapped[str] = mapped_column(String(20))


class Client(StandardColumns, Base):
    __tablename__ = "clients"
    __table_args__ = (
        check_in(
            "opcao_ibs_cbs",
            ("no_das", "regime_regular", "nao_informado"),
            "ck_clients_opcao_ibs_cbs",
        ),
        UniqueConstraint("tenant_id", "cnpj", name="uq_clients_tenant_cnpj"),
    )
    cnpj: Mapped[str] = mapped_column(String(14))
    razao_social: Mapped[str] = mapped_column(String(200))
    nome_contato: Mapped[str | None] = mapped_column(String(200))
    regime_tributario: Mapped[str] = mapped_column(String(40))
    municipio_ibge: Mapped[str] = mapped_column(String(7))
    uf: Mapped[str] = mapped_column(String(2))
    inscricao_municipal: Mapped[str | None] = mapped_column(String(30))
    anexo_simples: Mapped[str | None] = mapped_column(String(10))
    opcao_ibs_cbs: Mapped[str] = mapped_column(String(20), default="nao_informado")
    situacao: Mapped[str] = mapped_column(String(30), default="ativo")


class ClientContact(StandardColumns, Base):
    __tablename__ = "client_contacts"
    __table_args__ = (
        CheckConstraint(f"telefone_e164 ~ '{E164}'", name="ck_contacts_e164"),
        UniqueConstraint("tenant_id", "telefone_e164", name="uq_contacts_tenant_phone"),
    )
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    telefone_e164: Mapped[str] = mapped_column(String(16), index=True)
    nome: Mapped[str | None] = mapped_column(String(200))
    autorizado_a_solicitar: Mapped[bool] = mapped_column(Boolean, default=False)


class InvoiceProfile(StandardColumns, Base):
    __tablename__ = "invoice_profiles"
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    nome: Mapped[str] = mapped_column(String(200))
    palavras_chave: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    cod_servico_nacional: Mapped[str] = mapped_column(String(20))
    cod_tributacao_municipal: Mapped[str | None] = mapped_column(String(20))
    nbs: Mapped[str | None] = mapped_column(String(20))
    descricao_padrao: Mapped[str] = mapped_column(Text)
    aliquota_iss: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    retencao_iss: Mapped[bool] = mapped_column(Boolean, default=False)
    tomador_padrao: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    # CBS/IBS preview only (Calculadora RTC – Simples Nacional); never used in the DPS.
    c_ativ_sn: Mapped[str | None] = mapped_column(String(2))
    c_class_trib: Mapped[str | None] = mapped_column(String(6))


class SnAliquotaEfetiva(StandardColumns, Base):
    """Simples Nacional effective CBS/IBS rates of a client for one month, typed by the manager.

    ``anexos`` mirrors the calculator contract: ``{"III": {"pCBSSN": "2.3874", "pIBSSN": "0.0263",
    "semRedistribuicaoISS": {...}}}`` with decimal strings (the calculator uses every digit).
    """

    __tablename__ = "sn_aliquotas_efetivas"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "client_id", "competencia", name="uq_sn_aliquotas_client_competencia"
        ),
        CheckConstraint(
            "EXTRACT(DAY FROM competencia) = 1", name="ck_sn_aliquotas_competencia_mes"
        ),
    )
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    competencia: Mapped[date] = mapped_column(Date)
    fator_r: Mapped[bool | None] = mapped_column(Boolean)
    impedimento_sublimite: Mapped[bool] = mapped_column(Boolean, default=False)
    anexos: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ClientCredential(StandardColumns, Base):
    __tablename__ = "client_credentials"
    __table_args__ = (check_in("tipo", ("a1",), "ck_credentials_tipo"),)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(10), default="a1")
    referencia_segredo: Mapped[str] = mapped_column(String(500))  # reference only
    validade: Mapped[date | None] = mapped_column(Date)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


PROCURATION_SITUACOES = ("pendente", "ativa", "revogada", "expirada")
PROCURATION_VERIFICACOES = ("manual", "consulta_oficial")


class ClientProcuration(StandardColumns, Base):
    """e-CAC power of attorney granted by a client to the office. Holds no secret."""

    __tablename__ = "client_procurations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "client_id", name="uq_client_procurations_client"),
        check_in("situacao", PROCURATION_SITUACOES, "ck_client_procurations_situacao"),
        check_in(
            "forma_verificacao", PROCURATION_VERIFICACOES, "ck_client_procurations_verificacao"
        ),
    )
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    servicos: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    validade: Mapped[date | None] = mapped_column(Date)
    situacao: Mapped[str] = mapped_column(String(20), default="pendente")
    verificada_em: Mapped[date | None] = mapped_column(Date)
    forma_verificacao: Mapped[str] = mapped_column(String(20), default="manual")
    observacao: Mapped[str | None] = mapped_column(Text)


class OfficialSourceCheck(StandardColumns, Base):
    """A human-verified official source (layout, technical note, API docs) and its version."""

    __tablename__ = "official_source_checks"
    assunto: Mapped[str] = mapped_column(String(80), index=True)
    url: Mapped[str] = mapped_column(String(500))
    versao: Mapped[str | None] = mapped_column(String(80))
    data_publicacao: Mapped[date | None] = mapped_column(Date)
    verificado_em: Mapped[date | None] = mapped_column(Date)  # None = still to confirm
    verificado_por: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    observacao: Mapped[str | None] = mapped_column(Text)


class Conversation(StandardColumns, Base):
    __tablename__ = "conversations"
    __table_args__ = (CheckConstraint(f"telefone ~ '{E164}'", name="ck_conversations_e164"),)
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    telefone: Mapped[str] = mapped_column(String(16), index=True)
    ultima_mensagem_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


FLOW_SITUACOES = ("ativo", "concluido", "expirado", "cancelado")


class ConversationFlow(StandardColumns, Base):
    """State of a guided intake started from the automatic menu (one active per conversation)."""

    __tablename__ = "conversation_flows"
    __table_args__ = (
        check_in("situacao", FLOW_SITUACOES, "ck_conversation_flows_situacao"),
        Index(
            "uq_conversation_flows_ativo",
            "conversation_id",
            unique=True,
            postgresql_where=text("situacao = 'ativo'"),
        ),
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    intencao: Mapped[str | None] = mapped_column(String(40))  # None while the menu is open
    etapa: Mapped[str] = mapped_column(String(40), default="escolha")
    coletado: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    tentativas: Mapped[int] = mapped_column(Integer, default=0)
    lembrete_enviado: Mapped[bool] = mapped_column(Boolean, default=False)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    situacao: Mapped[str] = mapped_column(String(20), default="ativo")


class Message(StandardColumns, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("wa_message_id", name="uq_messages_wa_message_id"),
        check_in("direcao", ("in", "out"), "ck_messages_direcao"),
        CheckConstraint(
            "delivery_status IS NULL OR delivery_status IN ('sent', 'delivered', 'read', 'failed')",
            name="ck_messages_delivery_status",
        ),
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    wa_message_id: Mapped[str] = mapped_column(String(200))
    direcao: Mapped[str] = mapped_column(String(3))
    tipo: Mapped[str] = mapped_column(String(30))
    conteudo: Mapped[str | None] = mapped_column(Text)
    payload_bruto: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    delivery_status: Mapped[str | None] = mapped_column(String(20))  # outbound messages only
    delivery_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ServiceRequest(StandardColumns, Base):
    __tablename__ = "service_requests"
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    message_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    intent: Mapped[str | None] = mapped_column(String(50))
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[str] = mapped_column(String(40), default="received", index=True)
    missing_fields: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    review_notes: Mapped[str | None] = mapped_column(Text)


ROLLOUT_ESTADOS = ("ativo", "revertido")


class AiRollout(StandardColumns, Base):
    """Canary of a prompt/model per office: one stable and at most one candidate version.

    ``weight_bp`` is the share of requests sent to the candidate, in basis points (500 = 5%);
    0 means everything uses the stable version. Raising it is always an explicit action.
    """

    __tablename__ = "ai_rollouts"
    __table_args__ = (
        check_in("estado", ROLLOUT_ESTADOS, "ck_ai_rollouts_estado"),
        CheckConstraint("weight_bp BETWEEN 0 AND 10000", name="ck_ai_rollouts_weight"),
        Index("uq_ai_rollouts_tenant", "tenant_id", unique=True),
    )
    stable_prompt_version: Mapped[str | None] = mapped_column(String(40))  # None = current
    stable_model: Mapped[str | None] = mapped_column(String(100))  # None = the office's primary
    candidate_prompt_version: Mapped[str | None] = mapped_column(String(40))
    candidate_model: Mapped[str | None] = mapped_column(String(100))
    weight_bp: Mapped[int] = mapped_column(Integer, default=0)
    max_error_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.0500"))
    min_sample: Mapped[int] = mapped_column(Integer, default=20)
    estado: Mapped[str] = mapped_column(String(20), default="ativo")
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last (re)start
    revertido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_reversao: Mapped[str | None] = mapped_column(Text)


class LlmCall(StandardColumns, Base):
    __tablename__ = "llm_calls"
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("service_requests.id"), index=True
    )
    provider: Mapped[str] = mapped_column(String(30))
    modelo: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latencia_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30))
    erro: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(String(40))  # null on rows before 0009
    model_id: Mapped[str | None] = mapped_column(String(100))  # model the API reports using
    rollout_arm: Mapped[str | None] = mapped_column(String(10))  # stable | candidate | None


class NfseDraft(StandardColumns, Base):
    __tablename__ = "nfse_drafts"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"), index=True)
    profile_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoice_profiles.id"))
    valor: Mapped[Decimal] = mapped_column(Money)
    descricao: Mapped[str | None] = mapped_column(Text)
    tomador: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    competencia: Mapped[date | None] = mapped_column(Date)
    dps_xml: Mapped[str | None] = mapped_column(Text)
    validation_errors: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    versao: Mapped[int] = mapped_column(Integer, default=1)
    dps_serie: Mapped[str | None] = mapped_column(String(5))  # allocated once per request
    dps_numero: Mapped[int | None] = mapped_column(BigInteger)


class DpsSequence(StandardColumns, Base):
    """Last DPS number allocated per client and series (row-locked on allocation)."""

    __tablename__ = "dps_sequences"
    __table_args__ = (UniqueConstraint("client_id", "serie", name="uq_dps_sequences_client_serie"),)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    serie: Mapped[str] = mapped_column(String(5), default="1")
    ultimo_numero: Mapped[int] = mapped_column(BigInteger, default=0)


class TaxCalculation(StandardColumns, Base):
    __tablename__ = "tax_calculations"
    __table_args__ = (
        check_in("status", ("ok", "erro", "indisponivel"), "ck_tax_calculations_status"),
    )
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"), index=True)
    draft_versao: Mapped[int] = mapped_column(Integer)
    calculadora: Mapped[str] = mapped_column(String(30), default="rtc-simples")
    versao_app: Mapped[str | None] = mapped_column(String(50))
    versao_base: Mapped[str | None] = mapped_column(String(50))
    data_referencia: Mapped[date | None] = mapped_column(Date)
    request_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    response_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))
    alertas: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)


class NfseEmission(StandardColumns, Base):
    """One emission attempt (resumed across retries) of a draft version."""

    __tablename__ = "nfse_emissions"
    __table_args__ = (
        check_in(
            "situacao",
            ("sending", "authorized", "rejected", "unavailable", "blocked"),
            "ck_nfse_emissions_situacao",
        ),
    )
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"), index=True)
    draft_versao: Mapped[int] = mapped_column(Integer)
    dps_id: Mapped[str] = mapped_column(String(45))
    situacao: Mapped[str] = mapped_column(String(20))
    tentativas: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)
    chave_acesso: Mapped[str | None] = mapped_column(String(60))
    erros: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    mensagem: Mapped[str | None] = mapped_column(Text)


class Document(StandardColumns, Base):
    __tablename__ = "documents"
    __table_args__ = (check_in("tipo", ("dps_xml", "nfse_xml", "danfse_pdf"), "ck_documents_tipo"),)
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(20))
    caminho: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    chave_acesso: Mapped[str | None] = mapped_column(String(60))
    origem: Mapped[str | None] = mapped_column(String(50))


class Approval(StandardColumns, Base):
    __tablename__ = "approvals"
    __table_args__ = (
        check_in("acao", ("approve_emission", "approve_send", "reject"), "ck_approvals_acao"),
    )
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    acao: Mapped[str] = mapped_column(String(20))
    payload_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    usado: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(StandardColumns, Base):
    __tablename__ = "audit_logs"
    # Python-side clock (not the transaction's now()): entries written one after another in the
    # same transaction keep their real order, so the timeline of a request is chronological.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), server_default=func.now()
    )
    actor: Mapped[str] = mapped_column(String(64))  # 'system' | 'llm' | user_id
    acao: Mapped[str] = mapped_column(String(100))
    entidade: Mapped[str] = mapped_column(String(50))
    entidade_id: Mapped[str | None] = mapped_column(String(64))
    detalhes: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    resultado: Mapped[str | None] = mapped_column(String(30))
