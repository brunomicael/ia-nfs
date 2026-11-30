"""FastAPI dependency for the outbound WhatsApp client (overridable in tests).

This is one of the two places (with ``modules/delivery``) allowed to touch the outbound client.
"""

from typing import Annotated

from fastapi import Depends

from core.config import Settings, get_settings
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.http_client import HttpWhatsAppClient


def get_whatsapp_client(settings: Annotated[Settings, Depends(get_settings)]) -> WhatsAppClient:
    return HttpWhatsAppClient(
        settings.whatsapp_phone_number_id,
        settings.whatsapp_access_token.get_secret_value(),
        api_version=settings.whatsapp_api_version,
        timeout=settings.whatsapp_send_timeout_seconds,
    )
