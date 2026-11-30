"""Calculator input for the CBS/IBS preview, built ONLY from registered data (pure functions).

Facts come from the validated DPS of the draft version, so the preview matches exactly what the
manager approves (competence, service value, NBS, opSimpNac, regApTribSN, ISS taxation and
retention). The profile gives ``cAtivSN``/``cClassTrib``, the client gives the IBS/CBS option and
the manager-typed effective rates give ``aliquotasEfetivas``. Nothing comes from the AI and no
tomador data (CPF/CNPJ, name) ever enters the payload.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from lxml import etree

from modules.nfse.dps_builder import NS

TP_DOC_NFSE = "91"
PAYLOAD_VERSION = "1.0.0"
SIMPLES_REGIMES = frozenset({"simples_nacional", "mei"})
OP_MEI = "2"

# client.opcao_ibs_cbs -> regApIBSCBSSN (1 IBS e CBS pelo Simples; 3 ambos pelo regime regular).
# "2" (CBS pelo Simples, IBS pelo regular) has no registry value in the MVP.
REG_AP_IBS_CBS = {"no_das": "1", "regime_regular": "3", "nao_informado": "1"}
ALERT_OPCAO = (
    "Opção de apuração de IBS/CBS do cliente não informada: a prévia supõe apuração no DAS "
    "(IBS e CBS pelo Simples). Confirme a opção com o cliente."
)
NOT_APPLICABLE = "Não aplicável: cliente fora do Simples Nacional"


@dataclass(frozen=True)
class DpsFacts:
    competencia: date
    v_serv: Decimal
    nbs: str | None
    op_simp_nac: str
    reg_ap_trib_sn: str | None
    trib_issqn: str | None
    tp_ret_issqn: str | None


def _text(root: Any, path: str) -> str | None:
    el = root.find(path, {"n": NS})
    return el.text.strip() if el is not None and el.text else None


def dps_facts(dps_xml: str) -> DpsFacts:
    root = etree.fromstring(dps_xml.encode())
    inf = "n:infDPS"
    competencia = _text(root, f"{inf}/n:dCompet")
    v_serv = _text(root, f"{inf}/n:valores/n:vServPrest/n:vServ")
    op = _text(root, f"{inf}/n:prest/n:regTrib/n:opSimpNac")
    if not (competencia and v_serv and op):
        raise ValueError("DPS sem competência, valor do serviço ou opSimpNac")
    return DpsFacts(
        competencia=date.fromisoformat(competencia),
        v_serv=Decimal(v_serv),
        nbs=_text(root, f"{inf}/n:serv/n:cServ/n:cNBS"),
        op_simp_nac=op,
        reg_ap_trib_sn=_text(root, f"{inf}/n:prest/n:regTrib/n:regApTribSN"),
        trib_issqn=_text(root, f"{inf}/n:valores/n:trib/n:tribMun/n:tribISSQN"),
        tp_ret_issqn=_text(root, f"{inf}/n:valores/n:trib/n:tribMun/n:tpRetISSQN"),
    )


def missing_inputs(
    *,
    regime_tributario: str,
    c_ativ_sn: str | None,
    c_class_trib: str | None,
    rates_anexos: dict[str, Any] | None,
    configured: bool,
) -> str | None:
    """Why the calculator must not be called (``None`` when everything required is present)."""
    if regime_tributario not in SIMPLES_REGIMES:
        return NOT_APPLICABLE
    if not c_ativ_sn or not c_class_trib:
        return (
            "Perfil de nota sem atividade do Simples (cAtivSN) ou classificação tributária "
            "(cClassTrib): cadastre-os no perfil para calcular a prévia"
        )
    if not rates_anexos:
        return "Alíquotas efetivas do Simples não cadastradas para a competência"
    if not configured:
        return "Calculadora RTC não configurada (RTC_SIMPLES_URL)"
    return None


def build_input(
    facts: DpsFacts,
    *,
    operation_id: str,
    c_ativ_sn: str,
    c_class_trib: str,
    opcao_ibs_cbs: str,
    fator_r: bool | None,
    impedimento_sublimite: bool,
    rates_anexos: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """The ``nao-assistido`` NFS-e operation (exactly one item) and the alerts to show."""
    alerts: list[str] = []
    item: dict[str, Any] = {
        "numero": 1,
        "cAtivSN": c_ativ_sn,
        "cClassTrib": c_class_trib,
        "baseCalculo": format(facts.v_serv.quantize(Decimal("0.01")), "f"),
        "valorImpostoSeletivo": "0.00",
    }
    if facts.nbs:
        item["nbs"] = facts.nbs
    if facts.trib_issqn:
        item["tribISSQN"] = facts.trib_issqn
    if facts.tp_ret_issqn:
        item["tpRetISSQN"] = facts.tp_ret_issqn

    rates: dict[str, Any] = {"impedimentoSublimite": impedimento_sublimite}
    if fator_r is not None:
        rates["fatorR"] = fator_r
    for anexo, values in rates_anexos.items():
        rates[f"anexo{anexo}"] = values

    payload: dict[str, Any] = {
        "id": operation_id,
        "versao": PAYLOAD_VERSION,
        "data": facts.competencia.isoformat(),
        "tpDoc": TP_DOC_NFSE,
        "opSimpNac": facts.op_simp_nac,
        "aliquotasEfetivas": rates,
        "itens": [item],
    }
    if facts.op_simp_nac != OP_MEI:  # VSN-031/032: forbidden for MEI
        payload["regApIBSCBSSN"] = REG_AP_IBS_CBS.get(opcao_ibs_cbs, "1")
        if facts.reg_ap_trib_sn:
            payload["regApTribSN"] = facts.reg_ap_trib_sn
        if opcao_ibs_cbs not in ("no_das", "regime_regular"):
            alerts.append(ALERT_OPCAO)
    return payload, alerts
