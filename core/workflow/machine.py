"""The only place that changes a service request's status.

Every change is validated against the lifecycle table, serialized with a row lock and audited.
An invalid attempt is audited too and raises ``InvalidTransitionError``.
"""

from sqlalchemy.orm import Session

from core.audit import record
from core.workflow.states import ALL_STATES, CANCELLED, FINAL, TRANSITIONS
from database.models import ServiceRequest


class InvalidTransitionError(Exception):
    def __init__(self, source: str, target: str) -> None:
        super().__init__(f"transição inválida: {source} → {target}")
        self.source = source
        self.target = target


def can_transition(source: str, target: str) -> bool:
    if source not in ALL_STATES or target not in ALL_STATES:
        return False
    if target == CANCELLED:
        return source not in FINAL
    return target in TRANSITIONS[source]


def allowed_targets(source: str) -> frozenset[str]:
    """Where a request in ``source`` may go (used to decide which buttons to show)."""
    return frozenset(t for t in ALL_STATES if can_transition(source, t))


def transition(
    session: Session,
    request: ServiceRequest,
    to: str,
    *,
    actor: str,
    reason: str | None = None,
) -> ServiceRequest:
    """Move ``request`` to ``to``. ``actor`` is ``system``, ``llm`` or a user id."""
    session.flush()  # keep the caller's pending changes: refresh reloads from the database
    session.refresh(request, with_for_update=True)  # serialize: re-read under the row lock
    source = request.status
    details = {"from": source, "to": to, "motivo": reason}
    if not can_transition(source, to):
        record(session, tenant_id=request.tenant_id, actor=actor, acao="state_transition",
               entidade="service_requests", entidade_id=request.id, detalhes=details,
               resultado="invalid_transition")  # fmt: skip
        session.flush()
        raise InvalidTransitionError(source, to)
    request.status = to
    session.flush()
    record(session, tenant_id=request.tenant_id, actor=actor, acao="state_transition",
           entidade="service_requests", entidade_id=request.id, detalhes=details)  # fmt: skip
    return request
