"""compute_preview: records the CBS/IBS preview and never touches the DPS, draft or approval."""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, NfseDraft, SnAliquotaEfetiva, TaxCalculation
from modules.review import service as review
from modules.rtc.calculator import FakeRtcCalculator, RtcResult
from modules.rtc.preview import PreviewContext, compute_preview
from tests.integration.review_world import World

DPS = (Path(__file__).resolve().parents[1] / "fixtures/nfse/dps_valid.xml").read_text().strip()
DPS_2027 = DPS.replace("<dCompet>2026-11-01</dCompet>", "<dCompet>2027-01-01</dCompet>")
III = {"pCBSSN": "2.3874", "pIBSSN": "0.0263"}
CALCULATED = {
    "objetos": [{"nObj": 1, "estadoItem": "CALCULADO",
                 "tribCalc": {"vBC": "1500.00", "pCBSSN": "2.39", "vCBSSN": "35.85",
                              "pIBSSN": "0.03", "vIBSSN": "0.45"}}],
    "total": {"vCBSSNtot": "35.85", "vIBSSNtot": "0.45"},
}  # fmt: skip


class Env:
    def __init__(self, session: Session, *, opcao: str = "no_das") -> None:
        self.session = session
        self.w = World(session)
        self.w.client.opcao_ibs_cbs = opcao
        self.w.profile.c_ativ_sn, self.w.profile.c_class_trib = "07", "000001"
        rates = SnAliquotaEfetiva(tenant_id=self.w.tenant.id, client_id=self.w.client.id,
                                  competencia=date(2027, 1, 1), anexos={"III": III})  # fmt: skip
        session.add(rates)
        self.request = self.w.request("awaiting_review")
        self.draft = self.w.draft(self.request, dps=DPS_2027)
        session.flush()
        self.calc = FakeRtcCalculator(
            RtcResult(
                "ok", response=CALCULATED, versao_app="1.0.2", versao_base="V0074", http_status=200
            )  # fmt: skip
        )

    def run(self, calculator: Any = "default", versao: int = 1) -> str:
        calc = self.calc if calculator == "default" else calculator
        return compute_preview(self.session, self.request.id, versao, PreviewContext(calc))

    def rows(self) -> list[TaxCalculation]:
        return list(self.session.scalars(select(TaxCalculation)))


@pytest.fixture
def env(session: Session) -> Env:
    return Env(session)


def test_ok_records_everything(env: Env) -> None:
    assert env.run() == "ok"
    [row] = env.rows()
    assert (row.status, row.draft_versao, row.calculadora) == ("ok", 1, "rtc-simples")
    assert (row.versao_app, row.versao_base) == ("1.0.2", "V0074")
    assert row.data_referencia == date(2027, 1, 1)
    assert row.response_payload == CALCULATED and row.alertas == []
    sent = env.calc.received[0]
    assert sent == row.request_payload and sent["tpDoc"] == "91" and sent["data"] == "2027-01-01"
    assert sent["aliquotasEfetivas"]["anexoIII"] == III


def test_the_preview_never_changes_the_dps_draft_status_or_approval(env: Env) -> None:
    approval = review.approve(env.session, env.w.gestor, env.request.id)
    before = (env.draft.dps_xml, hashlib.sha256((env.draft.dps_xml or "").encode()).hexdigest(),
              env.draft.valor, env.draft.versao, env.request.status)  # fmt: skip
    env.calc.result = RtcResult("ok", response={"objetos": [{"tribCalc": {"vCBSSN": "999"}}]})
    env.run()
    env.session.refresh(env.draft)
    env.session.refresh(env.request)
    after = (env.draft.dps_xml, hashlib.sha256((env.draft.dps_xml or "").encode()).hexdigest(),
             env.draft.valor, env.draft.versao, env.request.status)  # fmt: skip
    assert after == before
    assert review.approval_still_valid(approval, env.draft)
    assert len(env.session.scalars(select(NfseDraft)).all()) == 1
    assert "IBSCBS" not in (env.draft.dps_xml or "")


def test_unset_option_is_calculated_with_an_alert(session: Session) -> None:
    env = Env(session, opcao="nao_informado")
    assert env.run() == "ok"
    assert any("não informada" in a for a in env.rows()[0].alertas)


def test_not_calculated_item_is_ok_with_the_state_in_the_alerts(env: Env) -> None:
    motivo = {"codigo": "CATIVSN_INADMISSIVEL_NO_DOCUMENTO", "descricao": "Atividade inadmissível"}
    item = {"nObj": 1, "estadoItem": "NAO_CALCULADO", "motivoEstado": motivo}
    env.calc.result = RtcResult("ok", response={"objetos": [item]})
    assert env.run() == "ok"
    assert env.rows()[0].alertas == ["Item 1: NAO_CALCULADO — Atividade inadmissível"]


def test_calculator_error_and_unavailable_are_recorded(env: Env) -> None:
    env.calc.result = RtcResult("erro", mensagem="VSN-015: Tipo de documento não suportado",
                                http_status=422)  # fmt: skip
    assert env.run() == "erro"
    env.calc.result = RtcResult("indisponivel", mensagem="A calculadora não respondeu a tempo")
    assert env.run() == "indisponivel"
    assert [(r.status, r.alertas[0]) for r in env.rows()] == [
        ("erro", "VSN-015: Tipo de documento não suportado"),
        ("indisponivel", "A calculadora não respondeu a tempo"),
    ]
    assert env.request.status == "awaiting_review"


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ("no_codes", "cAtivSN"),
        ("no_rates", "não cadastradas"),
        ("not_simples", "Não aplicável"),
        ("not_configured", "RTC_SIMPLES_URL"),
    ],
)
def test_missing_inputs_are_unavailable_without_calling(
    env: Env, change: str, fragment: str
) -> None:
    calculator: Any = env.calc
    if change == "no_codes":
        env.w.profile.c_ativ_sn = None
    elif change == "no_rates":
        env.session.query(SnAliquotaEfetiva).delete()
    elif change == "not_simples":
        env.w.client.regime_tributario = "lucro_presumido"
    else:
        calculator = None
    env.session.flush()
    assert env.run(calculator) == "indisponivel"
    [row] = env.rows()
    assert fragment in row.alertas[0] and row.request_payload is None
    assert env.calc.received == []


def test_invalid_or_missing_draft_is_ignored(env: Env) -> None:
    env.draft.validation_errors = ["erro"]
    env.session.flush()
    assert env.run() == "ignored" and env.rows() == []
    assert env.run(versao=7) == "ignored"


def test_audit_has_status_but_no_payloads(env: Env) -> None:
    env.run()
    [audit] = env.session.scalars(select(AuditLog).where(AuditLog.acao == "rtc_preview_recorded"))
    assert (audit.detalhes or {})["status"] == "ok" and audit.actor == "system"
    blob = json.dumps(audit.detalhes)
    assert "aliquotasEfetivas" not in blob and "vCBSSN" not in blob
