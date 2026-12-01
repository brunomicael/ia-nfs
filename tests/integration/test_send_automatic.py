"""send_automatic: fenced automatic messages (menu, coleta, confirmacao_registro)."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, Message, TenantSettings
from modules.delivery.automatic import HOURLY_LIMIT, AutoResult, send_automatic
from modules.intake_flow.catalog import CATALOG_VERSION
from modules.whatsapp.client import FakeWhatsAppClient, WhatsAppRejectedError
from tests.integration.auto_world import PHONE, SETTINGS_OFF, SETTINGS_ON, AutoWorld, later


def send(w: AutoWorld, wa: FakeWhatsAppClient, kind="menu", key="principal", params=None, **kw):  # type: ignore[no-untyped-def]
    settings = kw.pop("settings", SETTINGS_ON)
    return send_automatic(
        w.session, w.conversation, w.client, w.contact, to=PHONE, kind=kind, key=key,
        params=params, wa=wa, settings=settings, **kw,
    )  # fmt: skip


def audits(session: Session, acao: str) -> list[AuditLog]:
    session.flush()
    return list(session.scalars(select(AuditLog).where(AuditLog.acao == acao)))


def test_menu_is_sent_as_plain_text_and_audited_without_the_text(session: Session) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    result = send(w, wa, params={"nome": "Maria Souza"})
    assert result.outcome == "sent" and result.wa_message_id
    [(kind, data)] = wa.calls
    assert kind == "text" and data["to"] == PHONE and str(data["body"]).startswith("Olá, Maria!")
    out = session.scalars(select(Message).where(Message.direcao == "out")).one()
    assert out.tipo == "text" and out.delivery_status == "sent"
    [entry] = audits(session, "auto_message_sent")
    assert entry.actor == "system" and entry.entidade == "conversations"
    assert (entry.detalhes or {}).get("kind") == "menu"
    assert (entry.detalhes or {}).get("versao_catalogo") == CATALOG_VERSION
    assert "Emitir nota fiscal" not in str(entry.detalhes)  # the text never reaches the audit


@pytest.mark.parametrize(
    ("kind", "key"), [("documento", "x"), ("template", "principal"), ("menu", "inventada")]
)
def test_kind_or_text_outside_the_catalog_is_refused(session: Session, kind: str, key: str) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    result = send(w, wa, kind=kind, key=key)
    assert result.outcome == "refused" and wa.calls == []
    assert (audits(session, "auto_message_refused")[0].detalhes or {}).get("motivo") in (
        "tipo_fora_da_lista", "texto_fora_do_catalogo",
    )  # fmt: skip


def test_free_text_and_fiscal_parameters_are_impossible(session: Session) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    assert send(w, wa, params={"valor": "1500", "texto": "oi"}).outcome == "refused"
    assert wa.calls == []
    with pytest.raises(TypeError):
        send_automatic(  # type: ignore[call-arg]
            w.session, w.conversation, w.client, w.contact, to=PHONE, kind="menu", key="principal",
            text="olá livre", wa=wa, settings=SETTINGS_ON,
        )  # fmt: skip


def test_both_switches_must_be_on(session: Session) -> None:
    w, wa = AutoWorld(session, office_enabled=False), FakeWhatsAppClient()
    assert send(w, wa).reason == "envio_automatico_desligado"
    assert send(w, wa, settings=SETTINGS_OFF).reason == "envio_automatico_desligado"
    assert wa.calls == []
    ts = w.session.scalars(select(TenantSettings)).one()
    ts.auto_replies_enabled = True
    assert send(w, wa, settings=SETTINGS_OFF).reason == "envio_automatico_desligado"  # master off
    assert send(w, wa).outcome == "sent"


def test_unauthorized_contact_inactive_client_and_closed_window(session: Session) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    w.contact.autorizado_a_solicitar = False
    assert send(w, wa).reason == "contato_sem_permissao"
    w.contact.autorizado_a_solicitar = True
    w.client.situacao = "inativo"
    assert send(w, wa).reason == "contato_sem_permissao"
    w.client.situacao = "ativo"
    assert send(w, wa, now=later(30)).reason == "janela_24h_fechada"
    assert wa.calls == []
    assert len(audits(session, "auto_message_refused")) == 3


def test_one_menu_per_conversation_every_six_hours(session: Session) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    assert send(w, wa).outcome == "sent"
    assert send(w, wa).reason == "menu_recente"
    assert send(w, wa, kind="menu", key="lembrete").outcome == "sent"  # other texts are not menus
    assert send(w, wa, now=later(7)).outcome == "sent"  # 7 h later
    assert len(wa.calls) == 3


def test_hourly_limit_stops_everything_and_is_reported(session: Session) -> None:
    w, wa = AutoWorld(session), FakeWhatsAppClient()
    for _ in range(HOURLY_LIMIT):
        assert send(w, wa, kind="menu", key="lembrete").outcome == "sent"
    over = send(w, wa, kind="coleta", key="valor")
    assert over.outcome == "refused" and over.over_limit
    assert len(wa.calls) == HOURLY_LIMIT
    assert send(w, wa, kind="coleta", key="valor", now=later(1.5)).outcome == "sent"


def test_api_failure_is_audited_and_never_retried(session: Session) -> None:
    w = AutoWorld(session)
    wa = FakeWhatsAppClient(error=WhatsAppRejectedError("número inválido", 400))
    result = send(w, wa)
    assert result == AutoResult("failed", "falha_no_envio")
    assert len(wa.calls) == 1
    assert session.scalars(select(Message).where(Message.direcao == "out")).all() == []
    assert (audits(session, "auto_message_failed")[0].detalhes or {}).get(
        "erro"
    ) == "número inválido"


def test_timeline_shows_automatic_messages_with_the_system_as_author(session: Session) -> None:
    from core.workflow.states import NEEDS_HUMAN
    from database.models import ServiceRequest, User
    from modules.review import service as review

    w, wa = AutoWorld(session), FakeWhatsAppClient()
    gestor = User(tenant_id=w.tenant.id, nome="Gestora Ana", email="g@x.com", hash_senha="h",
                  papel="gestor")  # fmt: skip
    session.add(gestor)
    send(w, wa)
    send(w, wa, kind="menu", key="principal")  # refused: menu_recente
    request = ServiceRequest(
        tenant_id=w.tenant.id,
        client_id=w.client.id,
        message_ids=[w.inbound("3").id],
        intent="recalcular_guia",
        status=NEEDS_HUMAN,
        missing_fields=[],
    )
    session.add(request)
    session.flush()
    items = review.get_detail(session, gestor, request.id).timeline
    sent = [t for t in items if t.text == "Menu de opções enviado(a) automaticamente"]
    assert len(sent) == 1 and sent[0].actor == "Sistema" and sent[0].ok
    refused = [t for t in items if "não enviada: menu_recente" in t.text]
    assert len(refused) == 1 and not refused[0].ok
    assert not any(t.text.startswith("auto_message") for t in items)
