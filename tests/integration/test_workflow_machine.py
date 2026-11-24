import threading
import uuid

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from core.workflow.machine import InvalidTransitionError, transition
from database.models import AuditLog, ServiceRequest, Tenant


def make_request(session: Session, status: str = "processing") -> ServiceRequest:
    tenant = session.scalar(select(Tenant)) or Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    request = ServiceRequest(tenant_id=tenant.id, status=status)
    session.add(request)
    session.flush()
    return request


def logs(session: Session, request: ServiceRequest) -> list[AuditLog]:
    return list(
        session.scalars(
            select(AuditLog).where(
                AuditLog.entidade_id == str(request.id), AuditLog.acao == "state_transition"
            )
        )
    )


def test_valid_transition_changes_status_and_is_audited(session: Session) -> None:
    request = make_request(session)
    transition(session, request, "awaiting_review", actor="system", reason="ia concluiu")
    assert request.status == "awaiting_review"
    (log,) = logs(session, request)
    assert (log.actor, log.resultado) == ("system", "ok")
    assert log.detalhes == {"from": "processing", "to": "awaiting_review", "motivo": "ia concluiu"}


def test_invalid_transition_raises_and_is_audited(session: Session) -> None:
    request = make_request(session, "needs_human")
    user = str(uuid.uuid4())
    with pytest.raises(InvalidTransitionError) as exc:
        transition(session, request, "approved_emission", actor=user)
    assert (exc.value.source, exc.value.target) == ("needs_human", "approved_emission")
    assert "needs_human" in str(exc.value) and "approved_emission" in str(exc.value)
    assert request.status == "needs_human"
    (log,) = logs(session, request)
    assert (log.actor, log.resultado) == (user, "invalid_transition")
    assert log.detalhes == {"from": "needs_human", "to": "approved_emission", "motivo": None}


def test_final_state_cannot_change(session: Session) -> None:
    request = make_request(session, "cancelled")
    with pytest.raises(InvalidTransitionError):
        transition(session, request, "awaiting_review", actor="system")


def test_a_full_path_is_audited_step_by_step(session: Session) -> None:
    request = make_request(session, "received")
    for target in ("processing", "awaiting_review", "approved_emission", "issued"):
        transition(session, request, target, actor="system")
    steps = [(d.detalhes["from"], d.detalhes["to"]) for d in logs(session, request)]  # type: ignore[index]
    assert sorted(steps) == sorted([
        ("received", "processing"), ("processing", "awaiting_review"),
        ("awaiting_review", "approved_emission"), ("approved_emission", "issued"),
    ])  # fmt: skip


def test_two_simultaneous_approvals_only_one_wins(engine: Engine) -> None:
    with Session(engine) as s:
        request = make_request(s, "awaiting_review")
        s.commit()
        request_id = request.id
    barrier = threading.Barrier(2)
    results: list[str] = []

    def approve(who: str) -> None:
        with Session(engine) as s:
            req = s.get(ServiceRequest, request_id)
            assert req is not None
            barrier.wait()
            try:
                transition(s, req, "approved_emission", actor=who)
                results.append("ok")
            except InvalidTransitionError:
                results.append("invalid")
            s.commit()  # persists the audit of the failed attempt too

    threads = [threading.Thread(target=approve, args=(f"u{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["invalid", "ok"]
    with Session(engine) as s:
        assert s.get(ServiceRequest, request_id).status == "approved_emission"  # type: ignore[union-attr]
        outcomes = sorted(
            a.resultado or ""
            for a in s.scalars(select(AuditLog).where(AuditLog.acao == "state_transition"))
        )
        assert outcomes == ["invalid_transition", "ok"]
