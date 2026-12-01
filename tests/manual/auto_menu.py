"""Manual check of the automatic menu against the REAL WhatsApp Cloud API (never runs in CI).

Part 1, this script: sends the real catalog texts (menu, one question and the acknowledgements) to
YOUR OWN test number, to see how they look on the phone. Required environment:

    RUN_AUTO_MENU=1
    WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN   (from the Meta app)
    WHATSAPP_TEST_TO=+5531999999999                   (message the business number first, so the
                                                      24 h window is open)

    uv run python -m tests.manual.auto_menu

Part 2, by hand, with the whole stack (the real end-to-end check of the change):
  1. Review and approve the texts in ``modules/intake_flow/catalog.py`` (responsible's sign-off).
  2. ``AUTO_REPLIES_ENABLED=true`` in ``.env``; restart ``api`` and ``worker``.
  3. Panel → Menu automático → enable the office.
  4. Register ``WHATSAPP_TEST_TO`` as an authorized contact of an active client with an invoice
     profile (``SEED_CONTACT_PHONE`` in the seed does it).
  5. From that phone: ``oi`` → menu; ``1`` → answer the questions → the request appears in the
     queue as ``awaiting_review`` with a valid DPS. Then: ``3`` (accountant option) → fixed
     acknowledgement and ``needs_human``.
  6. Check: a number that is NOT a contact gets no reply; a sentence with content ("Bom dia,
     preciso de uma nota…") gets no menu; the timeline shows each automatic message as
     "Sistema"; only plain text is ever sent automatically; the DANFSe only leaves by the
     manager's click.
This script calls the client directly (it validates payloads and wording, not the business rules).
"""

import os

from modules.intake_flow.catalog import render
from modules.whatsapp.client import WhatsAppRejectedError, WhatsAppUnavailableError
from modules.whatsapp.http_client import HttpWhatsAppClient

SAMPLES: tuple[tuple[str, str, dict[str, object] | None], ...] = (
    ("menu", "principal", {"nome": "Cliente de Teste"}),
    ("coleta", "valor", None),
    ("coleta", "servico", {"servicos": ["Serviço de pintura", "Reforma"]}),
    ("confirmacao_registro", "emissao", None),
    ("confirmacao_registro", "contador", None),
)


def main() -> int:
    if os.environ.get("RUN_AUTO_MENU") != "1":
        print("Defina RUN_AUTO_MENU=1 para rodar (envia mensagens de verdade).")
        return 2
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
    to = os.environ.get("WHATSAPP_TEST_TO", "")
    if not (phone_id and token and to):
        print("Defina WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN e WHATSAPP_TEST_TO.")
        return 2
    client = HttpWhatsAppClient(phone_id, token, os.environ.get("WHATSAPP_API_VERSION", "v21.0"))
    for kind, key, params in SAMPLES:
        try:
            wa_id = client.send_text(to, render(kind, key, params))
        except WhatsAppRejectedError as exc:
            print(f"RECUSADO pela Meta em {kind}/{key} (HTTP {exc.http_status}): {exc.mensagem}")
            return 1
        except WhatsAppUnavailableError as exc:
            print(f"INDISPONÍVEL em {kind}/{key}: {exc.motivo}")
            return 1
        print(f"OK {kind}/{key}: wa_message_id={wa_id}")
    print("Confira o texto no aparelho e siga a parte 2 (roteiro manual completo).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
