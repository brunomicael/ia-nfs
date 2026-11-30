from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from modules.sn_rates.schemas import SnRatesIn, parse_competencia

III = {"p_cbs": "2,3874", "p_ibs": "0.0263",
       "sem_redistribuicao_iss": {"p_cbs": "2.3591", "p_ibs": "0.0260"}}  # fmt: skip


def make(**kw: Any) -> SnRatesIn:
    return SnRatesIn(**{"competencia": "2027-01", "anexos": {"III": III}, **kw})


def test_valid_rates_are_stored_in_the_calculator_shape() -> None:
    rates = make()
    assert rates.competencia == date(2027, 1, 1)
    assert rates.anexos_json() == {
        "III": {"pCBSSN": "2.3874", "pIBSSN": "0.0263",
                "semRedistribuicaoISS": {"pCBSSN": "2.3591", "pIBSSN": "0.0260"}}
    }  # fmt: skip


@pytest.mark.parametrize("value", ["2027-01", "2027-01-15", date(2027, 1, 20)])
def test_competencia_is_normalized_to_the_first_day(value: object) -> None:
    assert parse_competencia(value) == date(2027, 1, 1)


@pytest.mark.parametrize("value", ["2027-13", "jan/2027", "", None])
def test_invalid_competencia(value: object) -> None:
    with pytest.raises(ValueError, match="AAAA-MM"):
        parse_competencia(value)


@pytest.mark.parametrize(
    ("p_cbs", "fragment"),
    [
        ("150", "entre 0 e 100"),
        ("-1", "entre 0 e 100"),
        ("2.12345", "4 casas"),
        ("abc", "inválida"),
    ],
)
def test_invalid_rate_values(p_cbs: str, fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        make(anexos={"III": {**III, "p_cbs": p_cbs}})


def test_at_least_one_annex_with_cbs() -> None:
    with pytest.raises(ValidationError, match="ao menos um anexo"):
        make(anexos={})
    with pytest.raises(ValidationError, match="ao menos um anexo"):
        make(anexos={"I": {"p_cbs": "", "p_ibs": ""}})


def test_ibs_may_be_empty_only_with_sublimit_impediment() -> None:
    no_ibs = {"III": {"p_cbs": "2.3874", "p_ibs": ""}}
    with pytest.raises(ValidationError, match="sublimite"):
        make(anexos=no_ibs)
    ok = make(anexos=no_ibs, impedimento_sublimite=True)
    assert ok.anexos_json() == {"III": {"pCBSSN": "2.3874", "pIBSSN": None}}


def test_pair_without_iss_redistribution_only_for_annexes_iii_to_v() -> None:
    with pytest.raises(ValidationError, match="III, IV e V"):
        make(anexos={"I": {"p_cbs": "1", "p_ibs": "0.01",
                           "sem_redistribuicao_iss": {"p_cbs": "1", "p_ibs": "0.01"}}})  # fmt: skip


def test_empty_annexes_are_dropped_and_unknown_fields_refused() -> None:
    rates = make(anexos={"I": {}, "III": III})
    assert list(rates.anexos_json()) == ["III"]
    with pytest.raises(ValidationError):
        make(anexos={"VI": III})
    with pytest.raises(ValidationError):
        make(extra="x")
