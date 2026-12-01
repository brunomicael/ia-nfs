"""Pure parser for WhatsApp Cloud API webhook payloads."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
STATUSES = {"sent", "delivered", "read", "failed"}
IGNORED_TYPES = {"reaction"}


@dataclass(frozen=True)
class InboundMessage:
    wa_message_id: str
    from_phone: str  # E.164
    type: str
    text: str | None
    timestamp: datetime | None
    contact_name: str | None
    raw: dict[str, Any] = field(compare=False, default_factory=dict)


@dataclass(frozen=True)
class StatusEvent:
    wa_message_id: str
    status: str
    recipient_phone: str | None
    timestamp: datetime | None
    raw: dict[str, Any] = field(compare=False, default_factory=dict)


@dataclass(frozen=True)
class ParsedEvents:
    messages: list[InboundMessage]
    statuses: list[StatusEvent]


def to_e164(wa_id: object) -> str | None:
    """WhatsApp ids are digits without '+'. Returns None when not a valid number."""
    if not isinstance(wa_id, str):
        return None
    digits = re.sub(r"\D", "", wa_id)
    candidate = f"+{digits}"
    return candidate if E164.match(candidate) else None


def _interactive_id(raw: dict[str, Any]) -> str | None:
    """Identifier chosen in a list or button reply (``interactive.*_reply.id``)."""
    interactive = raw.get("interactive")
    if not isinstance(interactive, dict):
        return None
    reply = interactive.get(str(interactive.get("type")))
    chosen = reply.get("id") if isinstance(reply, dict) else None
    return chosen if isinstance(chosen, str) and chosen else None


def _timestamp(value: object) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(str(value)), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _contact_names(value: dict[str, Any]) -> dict[str, str]:
    names: dict[str, str] = {}
    for contact in value.get("contacts") or []:
        wa_id, profile = contact.get("wa_id"), contact.get("profile") or {}
        if isinstance(wa_id, str) and isinstance(profile.get("name"), str):
            names[wa_id] = profile["name"]
    return names


def parse_payload(data: object) -> ParsedEvents:
    """Extract messages and status events; malformed or irrelevant items are skipped."""
    messages: list[InboundMessage] = []
    statuses: list[StatusEvent] = []
    if not isinstance(data, dict):
        return ParsedEvents(messages, statuses)

    for entry in data.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            names = _contact_names(value)
            for raw in value.get("messages") or []:
                msg_id, mtype = raw.get("id"), raw.get("type")
                phone = to_e164(raw.get("from"))
                if not msg_id or not mtype or phone is None or mtype in IGNORED_TYPES:
                    continue
                body = raw.get("text", {}).get("body") if mtype == "text" else None
                if mtype == "interactive":
                    body = _interactive_id(raw)  # the chosen option id, e.g. "1"
                messages.append(
                    InboundMessage(
                        wa_message_id=str(msg_id),
                        from_phone=phone,
                        type=str(mtype),
                        text=body if isinstance(body, str) else None,
                        timestamp=_timestamp(raw.get("timestamp")),
                        contact_name=names.get(str(raw.get("from"))),
                        raw=raw,
                    )
                )
            for raw in value.get("statuses") or []:
                if not raw.get("id") or raw.get("status") not in STATUSES:
                    continue
                statuses.append(
                    StatusEvent(
                        wa_message_id=str(raw["id"]),
                        status=str(raw["status"]),
                        recipient_phone=to_e164(raw.get("recipient_id")),
                        timestamp=_timestamp(raw.get("timestamp")),
                        raw=raw,
                    )
                )
    return ParsedEvents(messages, statuses)
