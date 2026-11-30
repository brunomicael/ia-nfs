"""Manual check against the REAL WhatsApp Cloud API (never runs in CI).

Sends to YOUR OWN test number only. Required environment:

    RUN_WHATSAPP_SEND=1
    WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN   (from the Meta app)
    WHATSAPP_TEST_TO=+5531999999999                   (a number that may receive messages)

    uv run python -m tests.manual.send_whatsapp text|document|template [nome_do_template]

``text`` and ``document`` need the 24 h window open (message the business number first);
``template`` needs an approved template (WHATSAPP_TEMPLATE_LANGUAGE, default pt_BR) and sends the
recipient name as the single body parameter. This calls the client directly, bypassing the
``send_to_client`` guard on purpose: it validates the payloads, not the business rules.
If Meta refuses a payload, fix ``modules/whatsapp/http_client.py``.
"""

import os
import sys
from pathlib import Path

from modules.whatsapp.client import WhatsAppRejectedError, WhatsAppUnavailableError
from modules.whatsapp.http_client import HttpWhatsAppClient

PDF = Path(__file__).resolve().parents[1] / "fixtures" / "danfse" / "minimal.pdf"


def main() -> int:
    if os.environ.get("RUN_WHATSAPP_SEND") != "1":
        print("Defina RUN_WHATSAPP_SEND=1 para rodar (envia mensagem de verdade).")
        return 2
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
    to = os.environ.get("WHATSAPP_TEST_TO", "")
    if not (phone_id and token and to):
        print("Defina WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN e WHATSAPP_TEST_TO.")
        return 2
    mode = sys.argv[1] if len(sys.argv) > 1 else "text"
    client = HttpWhatsAppClient(phone_id, token, os.environ.get("WHATSAPP_API_VERSION", "v21.0"))
    try:
        if mode == "text":
            wa_id = client.send_text(to, "Teste do agente contábil: texto simples.")
        elif mode == "document":
            media = client.upload_media(PDF.read_bytes(), "teste.pdf", "application/pdf")
            wa_id = client.send_document(to, media, "teste.pdf", "Teste: DANFSe de exemplo.")
        elif mode == "template":
            name = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("WHATSAPP_TEMPLATE", "")
            language = os.environ.get("WHATSAPP_TEMPLATE_LANGUAGE", "pt_BR")
            wa_id = client.send_template(to, name, language, ["Cliente de Teste"])
        else:
            print("Modo inválido: use text, document ou template.")
            return 2
    except WhatsAppRejectedError as exc:
        print(f"RECUSADO pela Meta (HTTP {exc.http_status}): {exc.mensagem}")
        return 1
    except WhatsAppUnavailableError as exc:
        print(f"INDISPONÍVEL: {exc.motivo}")
        return 1
    print(f"OK: wa_message_id={wa_id}. Confira o aparelho e os eventos de status no webhook.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
