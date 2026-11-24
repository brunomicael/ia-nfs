"""Pure DPS (layout 1.01) builder. Unsigned, homologation only, no IBS/CBS group.

The XML is built as a tree (never string concatenation) so names and descriptions are escaped.
Nothing here reads AI output: every fiscal field comes from ``DpsInput`` (registered data).
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from lxml import etree

from modules.nfse import fiscal_mapping as fm
from modules.nfse.dps_input import DpsInput, digits
from modules.nfse.numbering import DpsNumber
from modules.requests.documents import is_valid_cpf

NS = "http://www.sped.fazenda.gov.br/nfse"
LAYOUT_VERSION = "1.01"
APP_VERSION = "0.1.0"
VER_APLIC = f"ContabilAI-{APP_VERSION}"  # at most 20 characters
TP_AMB_HOMOLOGACAO = "2"  # the MVP never builds a production DPS
TP_EMIT_PRESTADOR = "1"
TP_INSC_CNPJ = "2"
SP = ZoneInfo("America/Sao_Paulo")
CLOCK_MARGIN = timedelta(seconds=60)  # avoids "emission date in the future" on transmission


def _el(parent: etree._Element | None, tag: str, text: str | None = None) -> etree._Element:
    qname = f"{{{NS}}}{tag}"
    element = etree.Element(qname) if parent is None else etree.SubElement(parent, qname)
    if text is not None:
        element.text = text
    return element


def _dh_emi(now: datetime) -> str:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = (now - CLOCK_MARGIN).astimezone(SP).replace(microsecond=0)
    stamp = local.strftime("%Y-%m-%dT%H:%M:%S%z")
    return f"{stamp[:-2]}:{stamp[-2:]}"  # -0300 -> -03:00


def dps_id(municipio: str, cnpj: str, number: DpsNumber) -> str:
    """DPS + município(7) + tipo de inscrição(1) + CNPJ(14) + série(5) + número(15) = 45 chars."""
    return f"DPS{municipio}{TP_INSC_CNPJ}{cnpj}{int(number.serie):05d}{number.numero:015d}"


def build_dps(data: DpsInput, *, number: DpsNumber, now: datetime) -> str:
    if data.valor is None:
        raise ValueError("valor is required to build a DPS")
    op = fm.op_simp_nac(data.regime)
    competence = data.competencia or now.astimezone(SP).date().replace(day=1)

    root = etree.Element(f"{{{NS}}}DPS", nsmap={None: NS}, versao=LAYOUT_VERSION)
    inf = _el(root, "infDPS")
    inf.set("Id", dps_id(data.municipio_ibge, data.cnpj, number))
    _el(inf, "tpAmb", TP_AMB_HOMOLOGACAO)
    _el(inf, "dhEmi", _dh_emi(now))
    _el(inf, "verAplic", VER_APLIC)
    _el(inf, "serie", str(int(number.serie)))
    _el(inf, "nDPS", str(number.numero))
    _el(inf, "dCompet", competence.isoformat())
    _el(inf, "tpEmit", TP_EMIT_PRESTADOR)
    _el(inf, "cLocEmi", data.municipio_ibge)

    prest = _el(inf, "prest")
    _el(prest, "CNPJ", data.cnpj)
    if data.inscricao_municipal:
        _el(prest, "IM", data.inscricao_municipal)
    _el(prest, "xNome", data.razao_social)
    reg = _el(prest, "regTrib")
    _el(reg, "opSimpNac", op)
    apuration = fm.reg_ap_trib_sn(op)
    if apuration:
        _el(reg, "regApTribSN", apuration)
    _el(reg, "regEspTrib", fm.REG_ESP_TRIB_NONE)

    doc = data.tomador_documento
    if doc and data.tomador_nome and ((len(doc) == 11 and is_valid_cpf(doc)) or len(doc) == 14):
        toma = _el(inf, "toma")
        _el(toma, "CPF" if len(doc) == 11 else "CNPJ", doc)
        _el(toma, "xNome", data.tomador_nome)

    serv = _el(inf, "serv")
    _el(_el(serv, "locPrest"), "cLocPrestacao", data.municipio_ibge)
    c_serv = _el(serv, "cServ")
    _el(c_serv, "cTribNac", digits(data.cod_servico_nacional))
    if data.cod_tributacao_municipal:
        _el(c_serv, "cTribMun", data.cod_tributacao_municipal)
    _el(c_serv, "xDescServ", data.descricao)
    if data.nbs:
        _el(c_serv, "cNBS", digits(data.nbs))

    valores = _el(inf, "valores")
    _el(_el(valores, "vServPrest"), "vServ", f"{data.valor:.2f}")
    trib = _el(valores, "trib")
    trib_mun = _el(trib, "tribMun")
    _el(trib_mun, "tribISSQN", fm.TRIB_ISSQN_TAXABLE)
    _el(trib_mun, "tpRetISSQN", fm.tp_ret_issqn(data.retencao_iss))
    if fm.include_aliquota(op):
        _el(trib_mun, "pAliq", f"{data.aliquota_iss:.2f}")
    _el(_el(trib, "totTrib"), "indTotTrib", fm.IND_TOT_TRIB_NO)

    return str(etree.tostring(root, encoding="unicode"))
