"""Shared world for the end-to-end demo (CLAUDE.md section 17) and the audit sweeps.

Every external service is a fake (WhatsApp, LLM, NFS-e API, DANFSe generator); the real code runs
in between: intake, AI analysis, DPS, approvals, emission, DANFSe, delivery and the audit trail.
The manager's actions go through the real HTTP API (session + CSRF), the workers' steps are
called as the jobs call them.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.deps.whatsapp import get_whatsapp_client
from apps.api.routers.whatsapp import get_job_queue
from core.ai.keys import api_key_ref
from core.ai.provider import FakeLLMProvider, ok_call
from core.ai.schemas import Extraction
from core.config import Settings, get_settings
from core.security.credentials import InMemoryCredentialStore
from core.security.passwords import hash_password
from database.models import (
    Client,
    ClientContact,
    InvoiceProfile,
    Message,
    ServiceRequest,
    Tenant,
    TenantSettings,
    User,
)
from modules.danfse.client import FakeDanfseClient
from modules.danfse.generation import DanfseContext, generate_danfse
from modules.delivery.automatic import send_automatic
from modules.documents.storage import FileDocumentStorage
from modules.intake_flow.service import handle_inbound
from modules.nfse.certificates import env_password_name
from modules.nfse.client import FakeNfseClient, authorized
from modules.nfse.emission import EmissionContext, emit_nfse
from modules.requests.analysis import analyze_request
from modules.requests.intake import process_inbound_message
from modules.whatsapp.client import FakeWhatsAppClient
from modules.whatsapp.ingestion import apply_status, record_inbound
from modules.whatsapp.parser import InboundMessage, StatusEvent
from modules.whatsapp.queue import FakeJobQueue
from scripts.register_certificate import register_certificate
from tests.cert_factory import make_cert, write_pfx

PHONE = "+5531999999999"
PASSWORD = "senha-do-gestor-123"  # noqa: S105 - test password
CLIENT_CNPJ = "11444777000161"
BASE_URL = "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional"
CHAVE = "3106200" + "1" * 43
LATER = datetime.now(UTC) + timedelta(minutes=5)  # past the grouping window

# Markers planted in every secret / sensitive body: none may ever reach audit_logs.
LLM_KEY = "sk-ant-api03-MARCADORCHAVEIA"
PFX_PASSWORD = "MARCADORSENHAPFX"  # noqa: S105
META_TOKEN = "EAAB-MARCADORTOKENMETA"  # noqa: S105
BODY_MARK = "MARCADORCORPO"
XML_MARK = "MARCADORXML"
PDF_MARK = "MARCADORPDF"
SEND_MARK = "MARCADORENVIO"
TOMADOR_DOC = "52998224725"  # a CPF of the taker: never complete in the audit trail
SECRET_MARKERS = (LLM_KEY, PFX_PASSWORD, META_TOKEN, BODY_MARK, XML_MARK, PDF_MARK, SEND_MARK,
                  TOMADOR_DOC)  # fmt: skip


def extraction(**kw: Any) -> Extraction:
    base: dict[str, Any] = dict(
        intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint="pintura",
        amount="1500.00", description_extra=None, tomador={"nome": "Maria Souza"},
        competence=None, missing_fields=[], confidence=0.95,
        summary_for_manager="Pedido de NFS-e de pintura",
    )  # fmt: skip
    return Extraction.model_validate({**base, **kw})


class Demo:
    def __init__(
        self, engine: Engine, app_client: TestClient, tmp_path: Path, monkeypatch: Any
    ) -> None:
        self.engine, self.app = engine, app_client
        app: Any = app_client.app
        self.fastapi = app
        self.docs = tmp_path / "docs"
        self.storage = FileDocumentStorage(self.docs)
        self.certs = tmp_path / "certs"
        monkeypatch.setenv("STORAGE_DIR", str(self.docs))
        monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", META_TOKEN)
        monkeypatch.setenv("WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO", "doc_pronto")
        get_settings.cache_clear()
        self.settings = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
        self.wa = FakeWhatsAppClient()
        self.queue = FakeJobQueue()
        app.dependency_overrides[get_whatsapp_client] = lambda: self.wa
        app.dependency_overrides[get_job_queue] = lambda: self.queue
        self.store = InMemoryCredentialStore()
        self.env = {env_password_name("silva"): PFX_PASSWORD}
        self.n = 0
        with Session(engine) as s:
            tenant = Tenant(nome="Escritório Demo", cnpj="11222333000181")
            s.add(tenant)
            s.flush()
            self.tenant_id = tenant.id
            s.add(TenantSettings(
                tenant_id=tenant.id, llm_provider="anthropic", llm_model_primary="haiku-x",
                llm_model_fallback="sonnet-x", llm_fallback_enabled=True,
                llm_confidence_threshold=Decimal("0.80"),
                llm_api_key_ref=api_key_ref(tenant.id), llm_key_last4="CHAV",
            ))  # fmt: skip
            self.store.put(api_key_ref(tenant.id), LLM_KEY)
            client = Client(tenant_id=tenant.id, cnpj=CLIENT_CNPJ, razao_social="Pinturas Silva",
                            regime_tributario="simples_nacional", municipio_ibge="3106200",
                            uf="MG")  # fmt: skip
            s.add(client)
            s.flush()
            s.add(ClientContact(tenant_id=tenant.id, client_id=client.id, telefone_e164=PHONE,
                                autorizado_a_solicitar=True))  # fmt: skip
            s.add(InvoiceProfile(tenant_id=tenant.id, client_id=client.id,
                                 nome="Serviço de pintura", palavras_chave=["pintura"],
                                 cod_servico_nacional="07.02.01",
                                 descricao_padrao="Serviço de pintura predial",
                                 aliquota_iss=Decimal("2.5")))  # fmt: skip
            self.gestor_email = "gestor@demo.test"
            s.add(User(tenant_id=tenant.id, nome="Gestora Ana", email=self.gestor_email,
                       hash_senha=hash_password(PASSWORD), papel="gestor"))  # fmt: skip
            s.flush()
            write_pfx(self.certs, "silva", make_cert(CLIENT_CNPJ), PFX_PASSWORD)
            register_certificate(s, client_cnpj=CLIENT_CNPJ, ref="silva", certs_dir=self.certs,
                                 environ=self.env)  # fmt: skip
            s.commit()
        self.http = TestClient(app_client.app, follow_redirects=False)
        html = self.http.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": self.gestor_email, "password": PASSWORD, "csrf_token": m[1]}
        assert self.http.post("/panel/login", data=data).status_code == 303
        self.csrf = str(self.http.get("/session").json()["csrf_token"])

    # -- the customer and the workers ------------------------------------------------------
    def inbound(self, text: str, phone: str = PHONE) -> uuid.UUID:
        """A WhatsApp message arrives and the intake job runs. Returns the request id."""
        self.n += 1
        msg = InboundMessage(f"wamid.{uuid.uuid4()}", phone, "text", text, None, None,
                             {"from": phone.removeprefix("+")})  # fmt: skip
        with Session(self.engine) as s:
            message, _ = record_inbound(s, self.tenant_id, msg)
            s.flush()
            request = process_inbound_message(s, message.id)
            assert request is not None
            s.commit()
            return request.id

    def enable_auto_replies(self) -> None:
        """Turn the automatic menu on (office opt-in; the master switch is in ``auto_settings``)."""
        with Session(self.engine) as s:
            row = s.scalars(select(TenantSettings)).one()
            row.auto_replies_enabled = True
            s.commit()

    @property
    def auto_settings(self) -> Settings:
        return self.settings.model_copy(update={"auto_replies_enabled": True})

    def auto_say(self, text: str, phone: str = PHONE) -> uuid.UUID | None:
        """A message through the guided intake (the worker path). Returns a request id or None."""
        msg = InboundMessage(f"wamid.{uuid.uuid4()}", phone, "text", text, None, None,
                             {"from": phone.removeprefix("+")})  # fmt: skip
        with Session(self.engine) as s:
            message, _ = record_inbound(s, self.tenant_id, msg)
            s.flush()
            request = handle_inbound(
                s, message.id, group_window_seconds=20, settings=self.auto_settings,
                send=partial(send_automatic, wa=self.wa, settings=self.auto_settings),
            )  # fmt: skip
            s.commit()
            return request.id if request else None

    def analyze(self, request_id: uuid.UUID, result: Extraction | None) -> str:
        provider = FakeLLMProvider([ok_call(result)] if result else [])
        with Session(self.engine) as s:
            outcome = analyze_request(s, request_id, provider_factory=lambda key: provider,
                                      store=self.store, settings=self.settings,
                                      now=LATER)  # fmt: skip
            s.commit()
        return outcome

    def emit(self, request_id: uuid.UUID, api: FakeNfseClient) -> str:
        ctx = EmissionContext(BASE_URL, self.certs, lambda cert: api, self.storage, self.env)
        with Session(self.engine) as s:
            outcome = emit_nfse(s, request_id, ctx)
            s.commit()
        return outcome

    def danfse(self, request_id: uuid.UUID, pdf: bytes | None = None) -> str:
        api = FakeDanfseClient(result=pdf or b"%PDF-1.4\n% " + PDF_MARK.encode() + b"\n%%EOF\n")
        with Session(self.engine) as s:
            outcome = generate_danfse(s, request_id, DanfseContext(api, self.storage))
            s.commit()
        return outcome

    def delivery_event(self, wa_message_id: str, status: str) -> None:
        with Session(self.engine) as s:
            apply_status(s, StatusEvent(wa_message_id, status, None, datetime.now(UTC)))
            s.commit()

    # -- the manager (real HTTP API, session + CSRF) -----------------------------------------
    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.http.post(path, json=body or {}, headers={"X-CSRF-Token": self.csrf})

    def approve(self, request_id: uuid.UUID) -> Any:
        return self.post(f"/requests/{request_id}/approve")

    def send(self, request_id: uuid.UUID, text: str | None = None) -> Any:
        return self.post(f"/requests/{request_id}/send", {"text": text})

    def edit(self, request_id: uuid.UUID, body: dict[str, Any]) -> Any:
        return self.http.patch(f"/requests/{request_id}/draft", json=body,
                               headers={"X-CSRF-Token": self.csrf})  # fmt: skip

    def detail(self, request_id: uuid.UUID) -> str:
        return self.http.get(f"/panel/requests/{request_id}").text

    # -- inspection --------------------------------------------------------------------------
    def status(self, request_id: uuid.UUID) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, request_id).status  # type: ignore[union-attr]

    def outbound(self) -> list[Message]:
        with Session(self.engine) as s:
            return list(s.scalars(select(Message).where(Message.direcao == "out")))

    def happy_path(self) -> uuid.UUID:
        """Section 17 steps 1 to 7 up to (and including) delivered/read."""
        rid = self.inbound(f"Bom dia, preciso de uma nota de R$ 1.500,00 de pintura {BODY_MARK}")
        assert self.analyze(rid, extraction()) == "awaiting_review"
        assert self.approve(rid).status_code == 200
        api = FakeNfseClient(submit_results=[authorized(CHAVE, f"<NFSe>{XML_MARK}</NFSe>")])
        assert self.emit(rid, api) == "authorized"
        assert self.danfse(rid) == "generated"
        assert self.send(rid, f"Segue sua nota {SEND_MARK}").status_code == 200
        wa_id = self.outbound()[0].wa_message_id
        self.delivery_event(wa_id, "delivered")
        self.delivery_event(wa_id, "read")
        return rid
