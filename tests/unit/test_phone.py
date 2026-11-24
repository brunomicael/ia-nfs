import pytest

from modules.clients.phone import normalize_phone


@pytest.mark.parametrize(
    "raw",
    ["(31) 99999-9999", "31999999999", "+55 31 99999-9999", "+5531999999999"],
)
def test_normalizes_to_e164(raw: str) -> None:
    assert normalize_phone(raw) == "+5531999999999"


@pytest.mark.parametrize("raw", ["abc", "", "123"])
def test_invalid_phone_raises(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_phone(raw)
