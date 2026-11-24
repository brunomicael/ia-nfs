import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_job_queue
from database.models import Approval, AuditLog, ServiceRequest
from modules.whatsapp.queue import FakeJobQueue
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        with Session(engine) as s:
            w = World(s)
            self.review = w.request("awaiting_review")
            w.draft(self.review)
            self.approved = w.request("approved_emission", minutes=1)
            w.draft(self.approved)
            self.blocked = w.request("blocked_credentialing", minutes=2)
            w.draft(self.blocked)
            self.issued = w.request("issued", minutes=3)
            s.commit()
            self.ids = {
                "review": self.review.id,
                "approved": self.approved.id,
                "blocked": self.blocked.id,
                "issued": self.issued.id,
            }
            self.gestor, self.operador = w.gestor.email, w.operador.email

    def login(self, email: str) -> dict[str, str]:
        html = self.client.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert self.client.post("/panel/login", data=data).status_code == 303
        return {"X-CSRF-Token": str(self.client.get("/session").json()["csrf_token"])}

    def status(self, key: str) -> str:
        with Session(self.engine) as s:
            return str(s.get(ServiceRequest, self.ids[key]).status)  # type: ignore[union-attr]

    def actions(self) -> list[str]:
        with Session(self.engine) as s:
            return [a.acao for a in s.scalars(select(AuditLog).order_by(AuditLog.created_at))]


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def post(ctx: Ctx, key: str, action: str, headers: dict[str, str]):  # type: ignore[no-untyped-def]
    return ctx.client.post(f"/requests/{ctx.ids[key]}/{action}", headers=headers)


def test_approving_queues_the_emission_and_does_not_transmit(
    ctx: Ctx, job_queue: FakeJobQueue
) -> None:
    resp = post(ctx, "review", "approve", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and resp.json()["emission_queued"] is True
    assert ctx.status("review") == "approved_emission"  # not issued: the worker does that
    assert job_queue.emissions == [ctx.ids["review"]]


def test_a_refused_approval_queues_nothing(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    headers = ctx.login(ctx.gestor)
    assert post(ctx, "issued", "approve", headers).status_code == 409
    assert job_queue.emissions == []


def test_a_broken_queue_keeps_the_approval_and_is_audited(ctx: Ctx, app_client: TestClient) -> None:
    app_client.app.dependency_overrides[get_job_queue] = lambda: FakeJobQueue(fail=True)  # type: ignore[attr-defined]
    resp = post(ctx, "review", "approve", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and resp.json()["emission_queued"] is False
    assert ctx.status("review") == "approved_emission"
    assert "emission_enqueue_failed" in ctx.actions()
    with Session(ctx.engine) as s:
        assert s.scalars(select(Approval)).one().usado is False


def test_retry_from_approved_queues_again(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    resp = post(ctx, "approved", "retry-emission", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and ctx.status("approved") == "approved_emission"
    assert job_queue.emissions == [ctx.ids["approved"]]


def test_retry_from_blocked_credentialing_goes_back_to_approved(
    ctx: Ctx, job_queue: FakeJobQueue
) -> None:
    resp = post(ctx, "blocked", "retry-emission", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and ctx.status("blocked") == "approved_emission"
    assert job_queue.emissions == [ctx.ids["blocked"]]
    assert "emission_retry_requested" in ctx.actions()


@pytest.mark.parametrize("key", ["review", "issued"])
def test_retry_in_other_states_is_409_and_audited(
    ctx: Ctx, job_queue: FakeJobQueue, key: str
) -> None:
    resp = post(ctx, key, "retry-emission", ctx.login(ctx.gestor))
    assert resp.status_code == 409 and job_queue.emissions == []
    assert ctx.status(key) == ("awaiting_review" if key == "review" else "issued")
    assert "emission_retry_requested" in ctx.actions()


def test_retry_is_gestor_only_and_needs_csrf(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    op = ctx.login(ctx.operador)
    assert post(ctx, "blocked", "retry-emission", op).status_code == 403
    assert job_queue.emissions == []
    assert ctx.client.post(f"/requests/{ctx.ids['blocked']}/retry-emission").status_code == 403


def test_retry_of_an_unknown_request_is_404(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor)
    resp = ctx.client.post(f"/requests/{uuid.uuid4()}/retry-emission", headers=headers)
    assert resp.status_code == 404


# ---- panel ----


def panel_post(ctx: Ctx, key: str, action: str):  # type: ignore[no-untyped-def]
    path = f"/panel/requests/{ctx.ids[key]}"
    m = re.search(r'name="csrf_token" value="([^"]+)"', ctx.client.get(path).text)
    assert m
    return ctx.client.post(f"{path}/{action}", data={"csrf_token": m[1]})


def test_panel_approve_and_retry_queue_the_emission(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    ctx.login(ctx.gestor)
    resp = panel_post(ctx, "review", "approve")
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=approved")
    resp = panel_post(ctx, "blocked", "retry-emission")
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=retry")
    assert job_queue.emissions == [ctx.ids["review"], ctx.ids["blocked"]]


def test_panel_retry_refused_shows_the_reason(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    ctx.login(ctx.gestor)
    resp = panel_post(ctx, "issued", "retry-emission")
    assert resp.status_code == 409 and "só pode ser repetida" in resp.text
    assert job_queue.emissions == []
