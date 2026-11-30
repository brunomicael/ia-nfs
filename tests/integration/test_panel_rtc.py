"""CBS/IBS preview block in the request detail and the manual recalculation (step 6b)."""

import re
import uuid
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_job_queue
from database.models import AuditLog, ServiceRequest, TaxCalculation
from modules.whatsapp.queue import FakeJobQueue
from tests.integration.review_world import PASSWORD, World

NOTICE = (
    "Prévia calculada pela Calculadora de Tributos da Receita Federal. Não altera a nota emitida."
)
CALCULATED = {"objetos": [{"nObj": 1, "estadoItem": "CALCULADO", "tribCalc": {
    "vBC": "1500.00", "pCBSSN": "2.39", "vCBSSN": "35.85", "pIBSSN": "0.03", "vIBSSN": "0.45",
    "totalItem": "36.30", "tpRBSNDescricao": "Receita bruta - interna",
    "memoriaCalculo": {"cbs": "Memória CBS 35,85", "ibs": "Memória IBS 0,45"}}}]}  # fmt: skip
MOTIVO = {"descricao": "Atividade inadmissível"}
NOT_CALCULATED = {"objetos": [{"nObj": 1, "estadoItem": "NAO_CALCULADO", "motivoEstado": MOTIVO}]}


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        with Session(engine) as s:
            w = World(s)

            def req(minutes: int, **calc: Any) -> ServiceRequest:
                r = w.request("awaiting_review", minutes=minutes)
                w.draft(r, dps="<DPS/>")
                if calc:
                    s.add(TaxCalculation(tenant_id=w.tenant.id, request_id=r.id,
                                         versao_app="1.0.2", versao_base="V0074",
                                         data_referencia=date(2027, 1, 1),
                                         **{"draft_versao": 1, "alertas": [], **calc}))  # fmt: skip
                return r

            self.ids = {
                "ok": req(0, status="ok", response_payload=CALCULATED).id,
                "alert": req(1, status="ok", response_payload=CALCULATED,
                             alertas=["Opção de apuração de IBS/CBS do cliente não informada"]).id,
                "not_calc": req(2, status="ok", response_payload=NOT_CALCULATED,
                                alertas=["Item 1: NAO_CALCULADO — Atividade inadmissível"]).id,
                "unavailable": req(3, status="indisponivel",
                                   alertas=["Alíquotas efetivas do Simples não cadastradas"]).id,
                "error": req(4, status="erro",
                             alertas=["VSN-015: Tipo de documento não suportado"]).id,
                "outdated": req(5, status="ok", response_payload=CALCULATED, draft_versao=7).id,
                "pending": req(6).id,
            }  # fmt: skip
            invalid = w.request("awaiting_review", minutes=7)
            w.draft(invalid, dps="<DPS/>", errors=["erro"])
            self.ids["invalid"] = invalid.id
            other = w.make_client("Consultoria Presumida", "45723174000110")
            other.regime_tributario = "lucro_presumido"
            na = w.request("awaiting_review", client=other, minutes=8)
            w.draft(na, dps="<DPS/>")
            self.ids["na"] = na.id
            no_draft = w.request("awaiting_review", minutes=9)
            self.ids["no_draft"] = no_draft.id
            s.commit()
            self.gestor, self.operador = w.gestor.email, w.operador.email

    def session(self, email: str) -> TestClient:
        c = TestClient(self.client.app, follow_redirects=False)
        m = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/panel/login").text)
        assert m
        c.post("/panel/login", data={"email": email, "password": PASSWORD, "csrf_token": m[1]})
        return c

    def page(self, key: str, email: str | None = None) -> str:
        return self.session(email or self.gestor).get(f"/panel/requests/{self.ids[key]}").text


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def test_calculated_preview_shows_values_memory_versions_and_notice(ctx: Ctx) -> None:
    page = ctx.page("ok")
    assert "Prévia CBS/IBS — informativa" in page and NOTICE in page
    for text in ("R$ 1500.00", "2.39% · R$ 35.85", "0.03% · R$ 0.45", "R$ 36.30",
                 "Memória CBS 35,85", "Calculadora 1.0.2", "base V0074", "01/01/2027"):  # fmt: skip
        assert text in page, text
    assert "desatualizada" not in page and "Recalcular prévia" in page


def test_unset_option_alert_is_shown(ctx: Ctx) -> None:
    assert "Opção de apuração de IBS/CBS do cliente não informada" in ctx.page("alert")


def test_not_calculated_item_shows_the_reason_without_values(ctx: Ctx) -> None:
    page = ctx.page("not_calc")
    assert "não calculado" in page and "Atividade inadmissível" in page
    assert "R$ 35.85" not in page


def test_unavailable_and_error_show_the_reason(ctx: Ctx) -> None:
    unavailable = ctx.page("unavailable")
    assert "Prévia indisponível" in unavailable and "não cadastradas" in unavailable
    error = ctx.page("error")
    assert "Prévia com erro" in error and "VSN-015" in error


def test_outdated_pending_not_applicable_and_none(ctx: Ctx) -> None:
    assert "Prévia desatualizada" in ctx.page("outdated")
    assert "Prévia pendente" in ctx.page("pending")
    na = ctx.page("na")
    assert "Não aplicável" in na and "Recalcular prévia" not in na
    assert "Prévia CBS/IBS" not in ctx.page("no_draft")
    assert "Recalcular prévia" not in ctx.page("invalid")


def test_operator_sees_the_block_and_can_recalculate(ctx: Ctx) -> None:
    page = ctx.page("ok", ctx.operador)
    assert "Prévia CBS/IBS — informativa" in page and "Recalcular prévia" in page


# ---- manual recalculation ----


def api_post(ctx: Ctx, key: str, email: str) -> Any:
    c = ctx.session(email)
    token = c.get("/session").json()["csrf_token"]
    return c.post(f"/requests/{ctx.ids[key]}/rtc-preview", headers={"X-CSRF-Token": token})


def test_api_recalculation_by_both_roles(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    resp = api_post(ctx, "ok", ctx.operador)
    assert resp.status_code == 200 and resp.json()["previa_enfileirada"] is True
    assert api_post(ctx, "pending", ctx.gestor).status_code == 200
    assert job_queue.rtc_previews == [(ctx.ids["ok"], 1), (ctx.ids["pending"], 1)]


def test_api_recalculation_refused_without_a_valid_dps(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    assert api_post(ctx, "invalid", ctx.gestor).status_code == 409
    assert api_post(ctx, "no_draft", ctx.gestor).status_code == 409
    assert job_queue.rtc_previews == []
    with Session(ctx.engine) as s:
        refused = s.scalars(select(AuditLog).where(AuditLog.acao == "rtc_preview_requested")).all()
        assert {a.resultado for a in refused} == {"refused"}


def test_api_csrf_unknown_and_broken_queue(ctx: Ctx, app_client: TestClient) -> None:
    c = ctx.session(ctx.gestor)
    assert c.post(f"/requests/{ctx.ids['ok']}/rtc-preview").status_code == 403
    token = c.get("/session").json()["csrf_token"]
    unknown = c.post(f"/requests/{uuid.uuid4()}/rtc-preview", headers={"X-CSRF-Token": token})
    assert unknown.status_code == 404
    app_client.app.dependency_overrides[get_job_queue] = lambda: FakeJobQueue(fail=True)  # type: ignore[attr-defined]
    resp = c.post(f"/requests/{ctx.ids['ok']}/rtc-preview", headers={"X-CSRF-Token": token})
    assert resp.status_code == 200 and resp.json()["previa_enfileirada"] is False


def test_panel_recalculation(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    c = ctx.session(ctx.operador)
    path = f"/panel/requests/{ctx.ids['ok']}"
    m = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text)
    assert m
    resp = c.post(f"{path}/rtc-preview", data={"csrf_token": m[1]})
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=rtc")
    assert job_queue.rtc_previews == [(ctx.ids["ok"], 1)]
    bad = c.post(f"/panel/requests/{ctx.ids['invalid']}/rtc-preview", data={"csrf_token": m[1]})
    assert bad.status_code == 409 and "DPS válida" in bad.text
