import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "whatsapp"
NAMES = [
    "text_message", "multi_messages", "image_message", "document_message", "audio_message",
    "reaction_message", "status_sent", "status_delivered", "status_read", "status_failed",
    "text_no_ninth_digit", "unknown_sender", "interactive_list_reply", "interactive_button_reply",
]  # fmt: skip


def load(name: str) -> dict:  # type: ignore[type-arg]
    return json.loads((FIXTURES / f"{name}.json").read_text())  # type: ignore[no-any-return]


@pytest.mark.parametrize("name", NAMES)
def test_fixture_is_cloud_api_payload(name: str) -> None:
    data = load(name)
    assert data["object"] == "whatsapp_business_account"
    value = data["entry"][0]["changes"][0]["value"]
    assert value["messaging_product"] == "whatsapp"
    assert "messages" in value or "statuses" in value
