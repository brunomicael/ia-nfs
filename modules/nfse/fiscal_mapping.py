"""Fiscal mapping from registered data to DPS codes, in ONE place.

These rules are applied by the Sefin API, not by the XSD, so they are assumptions to be confirmed
in the manual test against Produção Restrita (step 7). A rejection there changes only this module.
"""

# client.regime_tributario -> opSimpNac (1 não optante, 2 MEI, 3 optante ME/EPP)
OP_SIMP_NAC = {
    "simples_nacional": "3",
    "mei": "2",
    "lucro_presumido": "1",
    "lucro_real": "1",
}
NOT_SIMPLES = "1"
ME_EPP = "3"

REG_ESP_TRIB_NONE = "0"
TRIB_ISSQN_TAXABLE = "1"
IND_TOT_TRIB_NO = "0"


def op_simp_nac(regime: str) -> str:
    return OP_SIMP_NAC[regime]


def reg_ap_trib_sn(op: str) -> str | None:
    """Only ME/EPP informs the apuration regime (1 = federal and municipal taxes via Simples)."""
    return "1" if op == ME_EPP else None


def tp_ret_issqn(retencao_iss: bool) -> str:
    """1 não retido, 2 retido pelo tomador."""
    return "2" if retencao_iss else "1"


def include_aliquota(op: str) -> bool:
    """Simples Nacional taxpayers do not inform the ISS rate in the DPS."""
    return op == NOT_SIMPLES
