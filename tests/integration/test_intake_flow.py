"""Greeting → menu → guided questions → request ready for review, with a fake WhatsApp."""

from datetime import datetime
from decimal import Decimal
from functools import partial

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import Settings
from database.models import (
    AuditLog,
    ConversationFlow,
    InvoiceProfile,
    LlmCall,
    Message,
    NfseDraft,
    ServiceRequest,
)
from modules.delivery.automatic import HOURLY_LIMIT, send_automatic
from modules.intake_flow.service import handle_inbound
from modules.whatsapp.client import FakeWhatsAppClient
from tests.integration.auto_world import SETTINGS_ON, AutoWorld, later


class Flow:
    def __init__(self, session: Session, *, office_enabled: bool = True) -> None:
        self.session = session
        self.w = AutoWorld(session, office_enabled=office_enabled)
        self.wa = FakeWhatsAppClient()
        self.send = partial(send_automatic, wa=self.wa, settings=SETTINGS_ON)
        self.profile = InvoiceProfile(
            tenant_id=self.w.tenant.id, client_id=self.w.client.id, nome="Serviço de pintura",
            palavras_chave=["pintura"], cod_servico_nacional="07.02.01",
            descricao_padrao="Serviço de pintura predial", aliquota_iss=Decimal("2.5"),
        )  # fmt: skip
        session.add(self.profile)
        session.flush()

    def say(
        self,
        text: str,
        *,
        tipo: str = "text",
        now: datetime | None = None,
        settings: Settings = SETTINGS_ON,
    ) -> ServiceRequest | None:
        message = self.w.inbound(text, tipo)
        return handle_inbound(
            self.session, message.id, group_window_seconds=20, settings=settings,
            send=self.send, now=now,
        )  # fmt: skip

    def sent(self) -> list[str]:
        return [str(data["body"]) for kind, data in self.wa.calls if kind == "text"]

    def flows(self) -> list[ConversationFlow]:
        self.session.flush()
        return list(
            self.session.scalars(select(ConversationFlow).order_by(ConversationFlow.created_at))
        )

    def requests(self) -> list[ServiceRequest]:
        self.session.flush()
        return list(self.session.scalars(select(ServiceRequest)))

    def actions(self) -> list[str]:
        self.session.flush()
        return [
            a.acao for a in self.session.scalars(select(AuditLog).order_by(AuditLog.created_at))
        ]


def test_a_greeting_gets_the_menu_and_creates_no_request(session: Session) -> None:
    f = Flow(session)
    assert f.say("Bom dia!") is None
    [menu] = f.sent()
    assert menu.startswith("Olá, Maria!") and "1 - Emitir nota fiscal" in menu
    assert f.requests() == []
    [flow] = f.flows()
    assert flow.situacao == "ativo" and flow.etapa == "escolha" and flow.intencao is None


def test_a_real_request_with_a_greeting_goes_straight_to_the_normal_path(session: Session) -> None:
    f = Flow(session)
    request = f.say("Bom dia, preciso de uma nota de R$ 1.500,00 de pintura")
    assert request is not None and request.status == "received"  # the AI path, as before
    assert f.wa.calls == [] and f.flows() == []


def test_with_the_switches_off_nothing_changes(session: Session) -> None:
    from database.models import TenantSettings
    from tests.integration.auto_world import SETTINGS_OFF

    f = Flow(session, office_enabled=False)  # office off, master on
    request = f.say("oi")
    assert request is not None and request.status == "received" and f.wa.calls == []
    session.scalars(select(TenantSettings)).one().auto_replies_enabled = True
    again = f.say("menu", settings=SETTINGS_OFF)  # office on, master off
    assert again is not None and f.wa.calls == [] and f.flows() == []


def test_unknown_unauthorized_and_inactive_never_get_a_reply(session: Session) -> None:
    f = Flow(session)
    f.w.contact.autorizado_a_solicitar = False
    request = f.say("oi")
    assert request is not None and request.status == "needs_human" and f.wa.calls == []
    f.w.contact.autorizado_a_solicitar = True
    f.w.client.situacao = "inativo"
    other = f.say("menu")
    assert other is not None and other.status == "needs_human" and f.wa.calls == []
    f.w.contact.telefone_e164 = "+5531988887777"  # the sender is no longer a known contact
    f.w.client.situacao = "ativo"
    unknown = f.say("oi")
    assert unknown is not None and unknown.intent == "unknown_sender" and f.wa.calls == []


def test_option_handled_by_the_accountant_acknowledges_and_flags_it(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    request = f.say("3")
    assert request is not None and request.status == "needs_human"
    assert request.intent == "recalcular_guia" and "contador" in (request.review_notes or "")
    assert f.sent()[-1] == "Anotei o seu pedido. O contador vai analisar e responder por aqui."
    assert f.flows()[0].situacao == "concluido"
    assert len(request.message_ids) == 1  # only the client's choice; the greeting is not part


@pytest.mark.parametrize(
    ("number", "intent"),
    [(2, "declaracao_faturamento"), (3, "recalcular_guia"), (4, "atualizar_parcelamento"),
     (5, "consultar_documento"), (6, "consultar_solicitacao"), (7, "atendimento_humano")],
)  # fmt: skip
def test_every_accountant_option_maps_to_its_intent(
    session: Session, number: int, intent: str
) -> None:
    f = Flow(session)
    f.say("oi")
    request = f.say(str(number))
    assert request is not None and request.intent == intent and request.status == "needs_human"
    assert request.extracted is None  # nothing is collected for these options
    assert f.sent()[-1].startswith("Anotei o seu pedido")


def test_invoice_flow_end_to_end_without_the_ai(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    assert f.say("1") is None and "Qual o valor" in f.sent()[-1]
    assert f.say("R$ 1.500,00") is None
    assert "1 - Serviço de pintura" in f.sent()[-1]
    assert f.say("1") is None and "CPF ou CNPJ" in f.sent()[-1]
    assert f.say("11.444.777/0001-61") is None and "nome de quem" in f.sent()[-1]
    assert f.say("Condomínio Sol") is None and "competência" in f.sent()[-1]
    request = f.say("11/2026")
    assert request is not None
    assert request.status == "awaiting_review" and request.intent == "emitir_nota_fiscal"
    assert (request.extracted or {})["origem"] == "menu_guiado"
    draft = session.scalars(select(NfseDraft).where(NfseDraft.request_id == request.id)).one()
    assert draft.valor == Decimal("1500.00") and draft.profile_id == f.profile.id
    assert draft.tomador == {
        "nome": "Condomínio Sol",
        "documento": "11444777000161",
        "tipo": "cnpj",
    }
    assert (
        str(draft.competencia) == "2026-11-01" and draft.descricao == "Serviço de pintura predial"
    )
    assert f.sent()[-1] == "Recebi os dados da nota. O contador vai conferir e retornar por aqui."
    assert session.scalars(select(LlmCall)).all() == []  # the AI chose nothing
    assert f.flows()[0].situacao == "concluido"
    assert len(request.message_ids) == 6  # choice + 5 answers (the greeting is not included)
    assert f.requests() == [request]  # answers never opened requests of their own


def test_skipping_the_optional_fields_uses_defaults(session: Session) -> None:
    f = Flow(session)
    for text in ("oi", "1", "1500", "1", "pular", "pular"):
        request = f.say(text)
    assert request is not None and request.status == "awaiting_review"
    draft = session.scalars(select(NfseDraft).where(NfseDraft.request_id == request.id)).one()
    assert draft.tomador == {"nome": None, "documento": None, "tipo": None}
    assert draft.competencia is not None and draft.competencia.day == 1


def test_invalid_answers_repeat_at_most_twice_then_the_manager_gets_it(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    assert f.say("quinhentos") is None and f.sent()[-1].startswith("Não consegui entender")
    assert f.say("muito") is None and f.sent()[-1].startswith("Não consegui entender")
    count = len(f.sent())
    request = f.say("nada")
    assert request is not None and request.status == "needs_human"
    assert request.intent == "emitir_nota_fiscal" and "valor" in (request.review_notes or "")
    assert len(f.sent()) == count  # no further automatic message
    assert f.flows()[0].situacao == "cancelado"


def test_service_outside_the_list_is_rejected_and_creates_nothing(session: Session) -> None:
    f = Flow(session)
    for text in ("oi", "1", "300"):
        f.say(text)
    assert f.say("9") is None and f.sent()[-1].startswith("Não consegui entender")
    assert session.scalars(select(InvoiceProfile)).all() == [f.profile]  # no profile invented
    assert f.requests() == []


def test_client_without_an_active_profile_goes_to_the_manager(session: Session) -> None:
    f = Flow(session)
    f.profile.ativo = False
    f.say("oi")
    request = f.say("1")
    assert request is not None and request.status == "needs_human"
    assert "sem perfil" in (request.review_notes or "")


def test_text_outside_the_menu_gets_one_reminder_then_the_normal_path(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    assert f.say("quero uma nota") is None and "responda com o número" in f.sent()[-1]
    request = f.say("preciso de uma nota de R$ 100,00 de pintura")
    assert request is not None and request.status == "received"  # regular analysis
    assert f.flows()[0].situacao == "cancelado"


def test_interactive_reply_chooses_like_a_number(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    assert f.say("1", tipo="interactive") is None and "Qual o valor" in f.sent()[-1]


def test_flow_expires_silently_and_the_next_message_is_a_new_entry(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    count = len(f.sent())
    request = f.say("1500", now=later(0.6))  # 36 min later
    assert request is not None and request.status == "received"  # treated as a new entry
    assert len(f.sent()) == count and f.flows()[0].situacao == "expirado"
    assert "auto_flow_expired" in f.actions()


def test_asking_for_the_menu_during_a_flow_is_just_an_invalid_answer(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    assert f.say("menu") is None and f.sent()[-1].startswith("Não consegui entender")
    assert [x.situacao for x in f.flows()] == ["ativo"]  # no second menu inside the 6 h limit
    assert sum(1 for t in f.sent() if t.startswith("Olá")) == 1


def test_a_new_menu_is_allowed_once_the_old_flow_expired_and_six_hours_passed(
    session: Session,
) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    assert f.say("oi", now=later(7)) is None  # silent expiry, then a fresh menu
    assert [x.situacao for x in f.flows()] == ["expirado", "ativo"]
    assert sum(1 for t in f.sent() if t.startswith("Olá")) == 2


def test_hourly_limit_hands_the_conversation_to_the_manager(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    for _ in range(HOURLY_LIMIT):  # saturate: each invalid answer is repeated or escalated
        out = f.say("xx")
        if out is not None:
            break
    last = f.requests()[-1]
    assert last.status == "needs_human"
    assert len(f.sent()) <= HOURLY_LIMIT


def test_hourly_limit_while_replying_escalates_with_the_reason(session: Session) -> None:
    f = Flow(session)
    f.say("oi")
    f.say("1")
    for _ in range(HOURLY_LIMIT - 2):  # fill the hour with other automatic messages
        f.w.session.add(
            AuditLog(
                tenant_id=f.w.tenant.id,
                actor="system",
                acao="auto_message_sent",
                entidade="conversations",
                entidade_id=str(f.w.conversation.id),
                detalhes={"kind": "menu", "chave": "lembrete"},
                resultado="ok",
            )  # fmt: skip
        )
    session.flush()
    request = f.say("1500")  # the next question would exceed the limit
    assert request is not None and request.status == "needs_human"
    assert "Limite de mensagens automáticas" in (request.review_notes or "")
    assert f.flows()[0].situacao == "cancelado"


def test_the_same_message_is_handled_once(session: Session) -> None:
    f = Flow(session)
    message = f.w.inbound("oi")
    for _ in range(2):
        handle_inbound(session, message.id, group_window_seconds=20, settings=SETTINGS_ON,
                       send=f.send)  # fmt: skip
    assert len(f.sent()) == 1 and len(f.flows()) == 1
    assert session.scalars(select(Message).where(Message.direcao == "out")).all().__len__() == 1


def test_audit_trail_of_the_flow(session: Session) -> None:
    f = Flow(session)
    for text in ("oi", "3"):
        f.say(text)
    acts = f.actions()
    for expected in ("auto_flow_started", "auto_inbound_handled", "auto_message_sent",
                     "auto_flow_completed", "request_created"):  # fmt: skip
        assert expected in acts


def test_every_flow_audit_action_is_known_to_the_timeline(session: Session) -> None:
    """The timeline falls back to the raw action name for unknown events: none may fall back."""
    from database.models import User
    from modules.review import service as review

    f = Flow(session)
    gestor = User(tenant_id=f.w.tenant.id, nome="Ana", email="a@x.com", hash_senha="h",
                  papel="gestor")  # fmt: skip
    session.add(gestor)
    for text in ("oi", "1", "x", "x", "x"):  # menu, choice, then 3 invalid answers: escalated
        request = f.say(text)
    assert request is not None
    detail = review.get_detail(session, gestor, request.id)
    raw = {a for a in f.actions() if a.startswith("auto_")}
    assert {"auto_flow_started", "auto_inbound_handled", "auto_flow_cancelled"} <= raw
    assert [t.text for t in detail.timeline if t.text in raw] == []
    assert any("Cliente escolheu uma opção" in t.text for t in detail.timeline)
