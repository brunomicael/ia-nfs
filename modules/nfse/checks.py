"""Completeness checks run before the XSD. Pure: each pendency is a Portuguese message."""

import re
from decimal import Decimal

from modules.clients.validation import REGIMES, normalize_cnpj
from modules.nfse.dps_input import DpsInput, digits
from modules.requests.documents import is_valid_cpf

MAX_DESCRIPTION = 2000
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # not representable in XML 1.0


def _valid_amount(value: Decimal | None) -> bool:
    if value is None or value <= 0:
        return False
    if value != value.quantize(Decimal("0.01")):
        return False  # more than 2 decimal places
    return len(str(int(value))) <= 15


def check_input(data: DpsInput) -> list[str]:
    problems: list[str] = []

    if not data.client_found:
        problems.append("Cliente não identificado: não há prestador para a DPS")
    else:
        try:
            normalize_cnpj(data.cnpj)
        except ValueError:
            problems.append("CNPJ do prestador (cliente) inválido")
        if not re.fullmatch(r"\d{7}", data.municipio_ibge or ""):
            problems.append("Município do prestador (código IBGE) inválido: use 7 dígitos")
        if data.regime not in REGIMES:
            problems.append("Regime tributário do cliente não reconhecido")
        if data.inscricao_municipal and len(data.inscricao_municipal) > 15:
            problems.append("Inscrição municipal do cliente excede 15 caracteres")

    if not data.profile_found:
        problems.append("Perfil de nota não definido para este cliente")
    else:
        if len(digits(data.cod_servico_nacional)) != 6:
            problems.append(
                "Código de serviço nacional do perfil deve ter 6 dígitos (ex.: 07.02.01)"
            )
        if data.nbs and len(digits(data.nbs)) != 9:
            problems.append("NBS do perfil deve ter 9 dígitos")
        if data.cod_tributacao_municipal and not re.fullmatch(
            r"\d{3}", data.cod_tributacao_municipal
        ):
            problems.append("Código de tributação municipal do perfil deve ter 3 dígitos")

    if not _valid_amount(data.valor):
        problems.append("Valor do serviço deve ser positivo, com até 2 casas decimais")
    if not data.descricao:
        problems.append("Descrição do serviço é obrigatória")
    elif len(data.descricao) > MAX_DESCRIPTION:
        problems.append(f"Descrição do serviço excede o limite de {MAX_DESCRIPTION} caracteres")

    if _CONTROL.search(data.descricao):
        problems.append("Descrição do serviço contém caracteres inválidos")
    for label, value in (
        ("razão social do prestador", data.razao_social),
        ("nome do tomador", data.tomador_nome or ""),
    ):
        if _CONTROL.search(value):
            problems.append(f"O campo {label} contém caracteres inválidos")

    doc = data.tomador_documento
    if doc:
        valid = (len(doc) == 11 and is_valid_cpf(doc)) or (len(doc) == 14 and _cnpj_ok(doc))
        if not valid:
            problems.append("Documento do tomador (CPF/CNPJ) inválido")
        if not data.tomador_nome:
            problems.append("Informe o nome do tomador (obrigatório quando há documento)")
        elif len(data.tomador_nome) > 300:
            problems.append("Nome do tomador excede 300 caracteres")
    return problems


def _cnpj_ok(value: str) -> bool:
    try:
        normalize_cnpj(value)
    except ValueError:
        return False
    return True
