"""Turn XSD issues into Portuguese messages a manager can act on (no XML paths, no jargon)."""

from modules.nfse.xsd_validator import XsdIssue

# fmt: off
LABELS = {
    "DPS": "DPS", "infDPS": "Dados da DPS", "Id": "Identificador da DPS", "tpAmb": "Ambiente",
    "dhEmi": "Data e hora de emissão", "verAplic": "Versão do aplicativo", "serie": "Série da DPS",
    "nDPS": "Número da DPS", "dCompet": "Competência", "tpEmit": "Emitente da DPS",
    "cLocEmi": "Município do prestador (IBGE)", "prest": "Prestador", "toma": "Tomador",
    "CNPJ": "CNPJ", "CPF": "CPF", "IM": "Inscrição municipal", "xNome": "Nome ou razão social",
    "regTrib": "Regime tributário", "opSimpNac": "Situação no Simples Nacional",
    "regApTribSN": "Regime de apuração do Simples Nacional",
    "regEspTrib": "Regime especial de tributação",
    "serv": "Serviço", "locPrest": "Local da prestação",
    "cLocPrestacao": "Município de prestação (IBGE)",
    "cServ": "Código do serviço", "cTribNac": "Código de serviço nacional",
    "cTribMun": "Código de tributação municipal", "xDescServ": "Descrição do serviço",
    "cNBS": "NBS", "valores": "Valores", "vServPrest": "Valor do serviço prestado",
    "vServ": "Valor do serviço", "trib": "Tributação", "tribMun": "Tributação municipal",
    "tribISSQN": "Tributação do ISS", "tpRetISSQN": "Retenção do ISS", "pAliq": "Alíquota de ISS",
    "totTrib": "Total de tributos", "indTotTrib": "Indicador de total de tributos",
}
# fmt: on

PHRASES = {
    "pattern": "formato inválido",
    "maxLength": "tamanho acima do permitido",
    "minLength": "vazio ou curto demais",
    "enumeration": "valor não permitido",
    "missing": "campo obrigatório ausente",
    "unexpected": "campo fora do lugar esperado",
    "malformed": "a DPS gerada está mal formada",
    "other": "valor inválido",
}


def humanize(issue: XsdIssue) -> str:
    phrase = PHRASES.get(issue.kind, PHRASES["other"])
    if issue.element is None:
        return phrase[0].upper() + phrase[1:]
    label = LABELS.get(issue.element, "Campo da DPS")
    return f"{label}: {phrase}"


def humanize_all(issues: list[XsdIssue]) -> list[str]:
    """One message per distinct problem, in order."""
    seen: list[str] = []
    for issue in issues:
        message = humanize(issue)
        if message not in seen:
            seen.append(message)
    return seen
