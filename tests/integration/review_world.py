"""Shared builder for review tests (queue, detail, actions, API, panel)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from core.security.passwords import hash_password
from database.models import (
    Client,
    Conversation,
    InvoiceProfile,
    Message,
    NfseDraft,
    ServiceRequest,
    Tenant,
    User,
)

PASSWORD = "senha-segura-123"
BASE = datetime(2026, 11, 1, 12, tzinfo=UTC)


class World:
    def __init__(self, session: Session, cnpj: str = "11222333000181") -> None:
        self.session = session
        self.tenant = Tenant(nome="Escritório", cnpj=cnpj)
        session.add(self.tenant)
        session.flush()
        self.gestor = self.user("Gestora Ana", "gestor", f"gestor.{cnpj}@x.com")
        self.operador = self.user("Operador Bia", "operador", f"operador.{cnpj}@x.com")
        self.client = self.make_client("Pinturas Silva Ltda", "11444777000161")
        self.other_client = self.make_client("Design Lima Ltda", "11222333000262")
        self.profile = InvoiceProfile(
            tenant_id=self.tenant.id, client_id=self.client.id, nome="Serviço de pintura",
            palavras_chave=["pintura"], cod_servico_nacional="07.02.01",
            descricao_padrao="Serviço de pintura predial", aliquota_iss=Decimal("2.5"),
        )  # fmt: skip
        session.add(self.profile)
        session.flush()
        self.n = 0

    def user(self, nome: str, papel: str, email: str) -> User:
        u = User(tenant_id=self.tenant.id, nome=nome, email=email,
                 hash_senha=hash_password(PASSWORD), papel=papel)  # fmt: skip
        self.session.add(u)
        self.session.flush()
        return u

    def make_client(self, nome: str, cnpj: str) -> Client:
        c = Client(
            tenant_id=self.tenant.id,
            cnpj=cnpj,
            razao_social=nome,
            regime_tributario="simples_nacional",
            municipio_ibge="3106200",
            uf="MG",
        )
        self.session.add(c)
        self.session.flush()
        return c

    def request(
        self,
        status: str = "awaiting_review",
        *,
        client: Client | None = None,
        minutes: int = 0,
        texts: tuple[str, ...] = ("Bom dia, preciso de uma nota de R$ 1.500,00 de pintura",),
        intent: str | None = "emitir_nota_fiscal",
        notes: str | None = "Pedido de NFS-e de pintura",
        missing: list[str] | None = None,
        extracted: dict[str, Any] | None = None,
    ) -> ServiceRequest:
        self.n += 1
        client = client or self.client
        phone = f"+55319999{self.n:05d}"
        conversation = Conversation(tenant_id=self.tenant.id, telefone=phone, client_id=client.id)
        self.session.add(conversation)
        self.session.flush()
        ids = []
        for i, text in enumerate(texts):
            m = Message(
                tenant_id=self.tenant.id,
                conversation_id=conversation.id,
                wa_message_id=f"wamid.{uuid.uuid4()}",
                direcao="in",
                tipo="text",
                conteudo=text,
                created_at=BASE + timedelta(minutes=minutes, seconds=i),
            )
            self.session.add(m)
            self.session.flush()
            ids.append(m.id)
        r = ServiceRequest(
            tenant_id=self.tenant.id, client_id=client.id, message_ids=ids, status=status,
            intent=intent, review_notes=notes, confidence=Decimal("0.930"),
            missing_fields=missing or [], extracted=extracted,
            created_at=BASE + timedelta(minutes=minutes),
        )  # fmt: skip
        self.session.add(r)
        self.session.flush()
        return r

    def draft(
        self,
        request: ServiceRequest,
        *,
        dps: str | None = "<DPS>ok</DPS>",
        errors: list[str] | None = None,
        valor: str = "1500.00",
    ) -> NfseDraft:
        d = NfseDraft(
            tenant_id=self.tenant.id, request_id=request.id, profile_id=self.profile.id,
            valor=Decimal(valor), descricao="Serviço de pintura predial",
            tomador={"nome": "João", "documento": None, "tipo": None}, dps_xml=dps,
            validation_errors=errors or [], versao=1,
        )  # fmt: skip
        self.session.add(d)
        self.session.flush()
        return d
