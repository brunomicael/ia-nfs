"""Helpers to turn Pydantic validation errors into Portuguese messages per form field."""

from pydantic import ValidationError

_BY_TYPE = {
    "missing": "Campo obrigatório",
    "string_too_short": "Campo obrigatório",
    "literal_error": "Valor inválido",
    "decimal_parsing": "Número inválido",
    "decimal_type": "Número inválido",
    "bool_parsing": "Valor inválido",
}


def errors_pt(exc: ValidationError) -> dict[str, str]:
    result: dict[str, str] = {}
    for err in exc.errors():
        field = str(err["loc"][0]) if err["loc"] else "_"
        msg = err["msg"].removeprefix("Value error, ") if err["type"] == "value_error" else None
        result.setdefault(field, msg or _BY_TYPE.get(err["type"], "Valor inválido"))
    return result
