"""Manual DANFSe regeneration: ``POST /requests/{id}/retry-danfse`` and its panel form."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_job_queue
from database.models import AuditLog, ServiceRequest
from modules.whatsapp.queue import FakeJobQueue
from tests.integration.test_emission_trigger import Ctx, panel_post, post


class DanfseCtx(Ctx):
    def __init__(self, client: TestClient, engine: Engine) -> None:
        super().__init__(client, engine)
        with Session(engine) as s:  # same office and client as the base fixture
            base = s.get(ServiceRequest, self.ids["issued"])
            assert base is not None
            ready = ServiceRequest(
                tenant_id=base.tenant_id, client_id=base.client_id, message_ids=[],
                status="ready_to_send", intent="emitir_nota_fiscal",
            )  # fmt: skip
            s.add(ready)
            s.commit()
            self.ids["ready"] = ready.id

    def refusals(self) -> list[AuditLog]:
        with Session(self.engine) as s:
            return list(
                s.scalars(
                    select(AuditLog).where(
                        AuditLog.acao == "danfse_retry_requested", AuditLog.resultado == "refused"
                    )
                )
            )


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> DanfseCtx:
    return DanfseCtx(app_client, engine)


def test_gestor_requeues_the_danfse_of_an_issued_request(
    ctx: DanfseCtx, job_queue: FakeJobQueue
) -> None:
    resp = post(ctx, "issued", "retry-danfse", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and resp.json()["danfse_queued"] is True
    assert job_queue.danfses == [ctx.ids["issued"]] and job_queue.emissions == []
    assert ctx.status("issued") == "issued"  # the worker moves it, not the request
    assert "danfse_retry_requested" in ctx.actions()


@pytest.mark.parametrize("key", ["ready", "review", "approved"])
def test_other_states_are_409_audited_and_queue_nothing(
    ctx: DanfseCtx, job_queue: FakeJobQueue, key: str
) -> None:
    resp = post(ctx, key, "retry-danfse", ctx.login(ctx.gestor))
    assert resp.status_code == 409 and job_queue.danfses == []
    assert len(ctx.refusals()) == 1


def test_operator_gets_403_and_csrf_is_required(ctx: DanfseCtx, job_queue: FakeJobQueue) -> None:
    op = ctx.login(ctx.operador)
    assert post(ctx, "issued", "retry-danfse", op).status_code == 403
    assert ctx.client.post(f"/requests/{ctx.ids['issued']}/retry-danfse").status_code == 403
    assert job_queue.danfses == []


def test_unknown_request_is_404(ctx: DanfseCtx) -> None:
    headers = ctx.login(ctx.gestor)
    assert (
        ctx.client.post(f"/requests/{uuid.uuid4()}/retry-danfse", headers=headers).status_code
        == 404
    )


def test_broken_queue_is_audited(ctx: DanfseCtx, app_client: TestClient) -> None:
    app_client.app.dependency_overrides[get_job_queue] = lambda: FakeJobQueue(fail=True)  # type: ignore[attr-defined]
    resp = post(ctx, "issued", "retry-danfse", ctx.login(ctx.gestor))
    assert resp.status_code == 200 and resp.json()["danfse_queued"] is False
    assert "danfse_enqueue_failed" in ctx.actions() and ctx.status("issued") == "issued"


def test_panel_form_queues_and_refuses(ctx: DanfseCtx, job_queue: FakeJobQueue) -> None:
    ctx.login(ctx.gestor)
    resp = panel_post(ctx, "issued", "retry-danfse")
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=danfse")
    assert job_queue.danfses == [ctx.ids["issued"]]
    resp = panel_post(ctx, "ready", "retry-danfse")
    assert resp.status_code == 409 and "só pode ser gerado de novo" in resp.text
    assert job_queue.danfses == [ctx.ids["issued"]]
