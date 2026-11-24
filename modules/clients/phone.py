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


def phone_variants(e164: str) -> list[str]:
    """The number plus its Brazilian mobile variant with/without the 9th digit.

    WhatsApp may deliver older mobile numbers without the extra 9 (``+55 31 9999-9999``),
    while the registry has them with it. Landlines and foreign numbers have no variant.
    """
    digits = e164.removeprefix("+")
    if not (digits.startswith("55") and digits.isdigit()):
        return [e164]
    national = digits[2:]  # DDD + subscriber number
    if len(national) == 11 and national[2] == "9":  # with the 9th digit
        return [e164, f"+55{national[:2]}{national[3:]}"]
    if len(national) == 10 and national[2] in "6789":  # mobile without the 9th digit
        return [e164, f"+55{national[:2]}9{national[2:]}"]
    return [e164]
