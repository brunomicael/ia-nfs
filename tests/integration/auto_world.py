"""Builder for automatic-menu tests: office, active client, authorized contact, open window."""

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from core.config import Settings
from database.models import Client, ClientContact, Conversation, Message, Tenant, TenantSettings

PHONE = "+5531999990001"
SETTINGS_ON = Settings(
    _env_file=None, database_url="postgresql+psycopg://u:p@h/d", auto_replies_enabled=True
)
SETTINGS_OFF = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")


class AutoWorld:
    def __init__(self, session: Session, *, office_enabled: bool = True) -> None:
        self.session = session
        self.tenant = Tenant(nome="Escritório", cnpj="11222333000181")
        session.add(self.tenant)
        session.flush()
        session.add(TenantSettings(tenant_id=self.tenant.id, auto_replies_enabled=office_enabled))
        self.client = Client(
            tenant_id=self.tenant.id, cnpj="11444777000161", razao_social="Pinturas Silva Ltda",
            regime_tributario="simples_nacional", municipio_ibge="3106200", uf="MG",
        )  # fmt: skip
        session.add(self.client)
        session.flush()
        self.contact = ClientContact(
            tenant_id=self.tenant.id, client_id=self.client.id, telefone_e164=PHONE,
            nome="Maria Souza", autorizado_a_solicitar=True,
        )  # fmt: skip
        self.conversation = Conversation(
            tenant_id=self.tenant.id, telefone=PHONE, client_id=self.client.id
        )
        session.add_all([self.contact, self.conversation])
        session.flush()
        self.inbound("oi")

    def inbound(self, text: str, tipo: str = "text") -> Message:
        message = Message(
            tenant_id=self.tenant.id, conversation_id=self.conversation.id,
            wa_message_id=f"wamid.{uuid.uuid4()}", direcao="in", tipo=tipo, conteudo=text,
            payload_bruto={"from": PHONE.removeprefix("+")},
        )  # fmt: skip
        self.session.add(message)
        self.session.flush()
        return message


def later(hours: float) -> datetime:
    from datetime import UTC, timedelta

    return datetime.now(UTC) + timedelta(hours=hours)
