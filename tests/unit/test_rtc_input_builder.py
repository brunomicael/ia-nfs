import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from modules.rtc.input_builder import (
    ALERT_OPCAO,
    NOT_APPLICABLE,
    build_input,
    dps_facts,
    missing_inputs,
)

DPS = (Path(__file__).resolve().parents[1] / "fixtures/nfse/dps_valid.xml").read_text()
III = {"pCBSSN": "2.3874", "pIBSSN": "0.0263",
       "semRedistribuicaoISS": {"pCBSSN": "2.3591", "pIBSSN": "0.0260"}}  # fmt: skip


def build(dps: str = DPS, opcao: str = "no_das", **kw: Any) -> tuple[dict[str, Any], list[str]]:
    args: dict[str, Any] = {"operation_id": "req-v1", "c_ativ_sn": "07", "c_class_trib": "000001",
                            "opcao_ibs_cbs": opcao, "fator_r": None, "impedimento_sublimite": False,
                            "rates_anexos": {"III": III}}  # fmt: skip
    return build_input(dps_facts(dps), **{**args, **kw})


def test_facts_come_from_the_dps() -> None:
    facts = dps_facts(DPS)
    assert facts.competencia == date(2026, 11, 1) and facts.v_serv == Decimal("1500.00")
    assert (facts.op_simp_nac, facts.reg_ap_trib_sn) == ("3", "1")
    assert (facts.trib_issqn, facts.tp_ret_issqn, facts.nbs) == ("1", "1", None)


def test_payload_for_an_nfse_of_a_simples_client() -> None:
    payload, alerts = build()
    assert alerts == []
    assert payload == {
        "id": "req-v1", "versao": "1.0.0", "data": "2026-11-01", "tpDoc": "91", "opSimpNac": "3",
        "regApIBSCBSSN": "1", "regApTribSN": "1",
        "aliquotasEfetivas": {"impedimentoSublimite": False, "anexoIII": III},
        "itens": [{"numero": 1, "cAtivSN": "07", "cClassTrib": "000001", "baseCalculo": "1500.00",
                   "valorImpostoSeletivo": "0.00", "tribISSQN": "1", "tpRetISSQN": "1"}],
    }  # fmt: skip


def test_nbs_from_the_dps_and_fator_r_when_informed() -> None:
    dps = DPS.replace("</xDescServ></cServ>", "</xDescServ><cNBS>101011100</cNBS></cServ>")
    payload, _ = build(dps, fator_r=True)
    assert payload["itens"][0]["nbs"] == "101011100"
    assert payload["aliquotasEfetivas"]["fatorR"] is True


@pytest.mark.parametrize(
    ("opcao", "reg", "alerted"),
    [("no_das", "1", False), ("regime_regular", "3", False), ("nao_informado", "1", True)],
)
def test_ibs_cbs_option_mapping(opcao: str, reg: str, alerted: bool) -> None:
    payload, alerts = build(opcao=opcao)
    assert payload["regApIBSCBSSN"] == reg
    assert (ALERT_OPCAO in alerts) is alerted


def test_mei_omits_the_apuration_fields() -> None:
    dps = DPS.replace(
        "<opSimpNac>3</opSimpNac><regApTribSN>1</regApTribSN>", "<opSimpNac>2</opSimpNac>"
    )
    payload, alerts = build(dps, opcao="nao_informado")
    assert payload["opSimpNac"] == "2"
    assert "regApIBSCBSSN" not in payload and "regApTribSN" not in payload and alerts == []


def test_no_tomador_data_in_the_payload() -> None:
    text = json.dumps(build()[0])
    assert "52998224725" not in text and "Joao" not in text and "11222333000181" not in text


def test_missing_inputs_reasons() -> None:
    ok: dict[str, Any] = {
        "regime_tributario": "simples_nacional", "c_ativ_sn": "07", "c_class_trib": "000001",
        "rates_anexos": {"III": III}, "configured": True,
    }  # fmt: skip
    assert missing_inputs(**ok) is None
    assert missing_inputs(**{**ok, "regime_tributario": "lucro_presumido"}) == NOT_APPLICABLE
    assert "cAtivSN" in (missing_inputs(**{**ok, "c_ativ_sn": None}) or "")
    assert "cClassTrib" in (missing_inputs(**{**ok, "c_class_trib": None}) or "")
    assert "não cadastradas" in (missing_inputs(**{**ok, "rates_anexos": None}) or "")
    assert "RTC_SIMPLES_URL" in (missing_inputs(**{**ok, "configured": False}) or "")
    assert missing_inputs(**{**ok, "regime_tributario": "mei"}) is None


def test_dps_without_required_facts_is_refused() -> None:
    with pytest.raises(ValueError):
        dps_facts(DPS.replace("<dCompet>2026-11-01</dCompet>", ""))
