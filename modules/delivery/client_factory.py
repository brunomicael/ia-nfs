"""Builds the real outbound WhatsApp client for the worker (kept inside ``modules/delivery``)."""

from core.config import Settings
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.http_client import HttpWhatsAppClient


def make_whatsapp_client(settings: Settings) -> WhatsAppClient:
    return HttpWhatsAppClient(
        settings.whatsapp_phone_number_id,
        settings.whatsapp_access_token.get_secret_value(),
        api_version=settings.whatsapp_api_version,
        timeout=settings.whatsapp_send_timeout_seconds,
    )
