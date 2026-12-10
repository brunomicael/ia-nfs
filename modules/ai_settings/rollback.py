"""Automatic rollback of the AI canary when the candidate's error rate passes the limit.

Checked right after every request served by the candidate (so a degraded candidate is cut off
within one request), and also on demand (``scripts.canary verificar``, job ``check_canary``).
Rolling back sets the weight to 0%, marks the canary reverted and records ``ai_canary_rollback``
in ``audit_logs``. It never raises the weight again: that is an explicit action.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.ai.canary import CANDIDATE
from core.audit import record
from database.models import AiRollout, LlmCall
from modules.ai_settings.costs import NOT_AN_ERROR
from modules.ai_settings.rollout import candidate_version, default_model_for, stable_version

logger = logging.getLogger(__name__)

WINDOW = timedelta(hours=24)  # only recent calls judge the candidate
NONE, INSUFFICIENT, OK, ROLLED_BACK = "none", "insufficient_sample", "within_limit", "rolled_back"


@dataclass(frozen=True)
class CanaryCheck:
    outcome: str
    calls: int = 0
    errors: int = 0
    error_rate: Decimal | None = None


def check_canary(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    now: datetime | None = None,
    window: timedelta = WINDOW,
    default_model: str | None = None,
) -> CanaryCheck:
    now = now or datetime.now(UTC)
    row = session.scalar(
        select(AiRollout).where(AiRollout.tenant_id == tenant_id).with_for_update()
    )  # locked: two workers must not both roll back (or double-audit)
    if row is None or row.estado != "ativo" or row.weight_bp <= 0:
        return CanaryCheck(NONE)
    stable = stable_version(row, default_model or default_model_for(session, tenant_id))
    candidate = candidate_version(row, stable)
    if candidate is None:
        return CanaryCheck(NONE)

    since = now - window
    if row.iniciado_em is not None and row.iniciado_em > since:
        since = row.iniciado_em  # calls of an earlier candidate do not count
    base = (
        LlmCall.tenant_id == tenant_id,
        LlmCall.rollout_arm == CANDIDATE,
        LlmCall.created_at >= since,
    )
    calls = session.scalar(select(func.count()).select_from(LlmCall).where(*base)) or 0
    errors = (
        session.scalar(
            select(func.count())
            .select_from(LlmCall)
            .where(*base, LlmCall.status.not_in(NOT_AN_ERROR))
        )
        or 0
    )
    if calls < row.min_sample:
        return CanaryCheck(INSUFFICIENT, calls, errors)
    rate = (Decimal(errors) / calls).quantize(Decimal("0.0001"))
    if rate <= row.max_error_rate:  # only a rate above the limit rolls back
        return CanaryCheck(OK, calls, errors, rate)

    previous = row.weight_bp
    row.weight_bp = 0
    row.estado = "revertido"
    row.revertido_em = now
    row.motivo_reversao = (
        f"taxa de erro {rate:.2%} acima do limite {row.max_error_rate:.2%} "
        f"({errors} erros em {calls} chamadas)"
    )
    record(
        session, tenant_id=tenant_id, actor="system", acao="ai_canary_rollback",
        entidade="ai_rollouts", entidade_id=row.id,
        detalhes={"candidata": candidate.key, "estavel": stable.key,
                  "taxa_observada": str(rate), "limite": f"{row.max_error_rate:.4f}",
                  "chamadas": calls, "erros": errors, "peso_anterior_bp": previous},
        resultado="alerta",
    )  # fmt: skip
    logger.warning("AI canary %s rolled back: %s", candidate.key, row.motivo_reversao)
    return CanaryCheck(ROLLED_BACK, calls, errors, rate)


def check_all(session: Session, *, now: datetime | None = None) -> list[CanaryCheck]:
    """Every active canary (for a periodic/manual run)."""
    tenant_ids = session.scalars(
        select(AiRollout.tenant_id).where(AiRollout.estado == "ativo", AiRollout.weight_bp > 0)
    ).all()
    return [check_canary(session, t, now=now) for t in tenant_ids]
