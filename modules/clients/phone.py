"""Phone normalization to E.164 (default region: Brazil)."""

import phonenumbers


def normalize_phone(raw: str, region: str = "BR") -> str:
    """Return the E.164 form of ``raw`` or raise ``ValueError``."""
    try:
        parsed = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError(f"invalid phone number: {raw!r}") from exc
    if not phonenumbers.is_possible_number(parsed):
        raise ValueError(f"invalid phone number: {raw!r}")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
