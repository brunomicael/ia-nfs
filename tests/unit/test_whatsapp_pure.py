import json
from pathlib import Path

import pytest

from modules.clients.phone import phone_variants
from modules.whatsapp.parser import parse_payload, to_e164
from modules.whatsapp.signature import compute_signature, is_valid_signature

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "whatsapp"


def load(name: str) -> object:
    return json.loads((FIXTURES / f"{name}.json").read_text())


# ---- signature ----


def test_valid_signature() -> None:
    body = b'{"a": 1}'
    assert is_valid_signature("segredo", body, compute_signature("segredo", body))


def test_invalid_missing_or_tampered_signature() -> None:
    body = b'{"a": 1}'
    good = compute_signature("segredo", body)
    assert not is_valid_signature("segredo", body, compute_signature("outro", body))
    assert not is_valid_signature("segredo", b'{"a": 2}', good)
    assert not is_valid_signature("segredo", body, None)
    assert not is_valid_signature("segredo", body, "")
    assert not is_valid_signature("segredo", body, "sha256=")


def test_empty_secret_fails_closed() -> None:
    body = b"{}"
    assert not is_valid_signature("", body, compute_signature("", body))


# ---- parser ----


def test_text_message() -> None:
    parsed = parse_payload(load("text_message"))
    assert parsed.statuses == []
    (m,) = parsed.messages
    assert (m.wa_message_id, m.from_phone, m.type) == ("wamid.TEXT1", "+5531999999999", "text")
    assert m.text and "serviço de pintura" in m.text
    assert m.contact_name == "Cliente" and m.timestamp is not None


def test_multiple_messages_in_one_payload() -> None:
    ids = [m.wa_message_id for m in parse_payload(load("multi_messages")).messages]
    assert ids == ["wamid.TEXT2", "wamid.TEXT3"]


@pytest.mark.parametrize(
    ("name", "kind"),
    [("image_message", "image"), ("document_message", "document"), ("audio_message", "audio")],
)
def test_media_messages_keep_metadata_without_text(name: str, kind: str) -> None:
    (m,) = parse_payload(load(name)).messages
    assert m.type == kind and m.text is None
    assert m.raw[kind]["id"].startswith("MEDIA")


def test_reaction_is_ignored() -> None:
    parsed = parse_payload(load("reaction_message"))
    assert parsed.messages == [] and parsed.statuses == []


@pytest.mark.parametrize("status", ["sent", "delivered", "read", "failed"])
def test_status_events(status: str) -> None:
    parsed = parse_payload(load(f"status_{status}"))
    assert parsed.messages == []
    (s,) = parsed.statuses
    assert (s.wa_message_id, s.status, s.recipient_phone) == (
        "wamid.OUT1", status, "+5531999999999",
    )  # fmt: skip


def test_number_without_ninth_digit_is_kept_as_received() -> None:
    (m,) = parse_payload(load("text_no_ninth_digit")).messages
    assert m.from_phone == "+553199999999"


EMPTY_MESSAGE: dict[str, object] = {"entry": [{"changes": [{"value": {"messages": [{}]}}]}]}


@pytest.mark.parametrize(
    "junk", [None, [], "x", 1, {}, {"entry": None}, {"entry": [None]}, EMPTY_MESSAGE]
)
def test_malformed_payloads_yield_nothing(junk: object) -> None:
    parsed = parse_payload(junk)
    assert parsed.messages == [] and parsed.statuses == []


def test_invalid_status_and_sender_are_skipped() -> None:
    payload = {"entry": [{"changes": [{"value": {
        "statuses": [{"id": "x", "status": "weird"}],
        "messages": [{"id": "m", "type": "text", "from": "abc", "text": {"body": "oi"}}],
    }}]}]}  # fmt: skip
    parsed = parse_payload(payload)
    assert parsed.messages == [] and parsed.statuses == []


def test_to_e164() -> None:
    assert to_e164("5531999999999") == "+5531999999999"
    assert to_e164("abc") is None and to_e164(None) is None and to_e164("123") is None


# ---- phone variants ----


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("+5531999999999", ["+5531999999999", "+553199999999"]),  # with 9 -> also without
        ("+553199999999", ["+553199999999", "+5531999999999"]),  # without 9 -> also with
        ("+553133334444", ["+553133334444"]),  # landline: no variant
        ("+14155552671", ["+14155552671"]),  # foreign: no variant
        ("+5511977776666", ["+5511977776666", "+551177776666"]),
    ],
)
def test_phone_variants(number: str, expected: list[str]) -> None:
    assert phone_variants(number) == expected


@pytest.mark.parametrize(
    ("name", "expected"), [("interactive_list_reply", "1"), ("interactive_button_reply", "7")]
)
def test_interactive_reply_is_read_as_the_chosen_id(name: str, expected: str) -> None:
    [msg] = parse_payload(load(name)).messages
    assert msg.type == "interactive" and msg.text == expected


def test_interactive_without_an_id_keeps_no_text() -> None:
    data = load("interactive_list_reply")
    data["entry"][0]["changes"][0]["value"]["messages"][0]["interactive"] = {"type": "nfm_reply"}  # type: ignore[index]
    [msg] = parse_payload(data).messages
    assert msg.type == "interactive" and msg.text is None
