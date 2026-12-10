"""Canary of the AI prompt/model: which version serves a request, and how it is started/stopped.

Only the extraction prompt and model change. Every deterministic check (amount cross-check,
profile matching, confidence threshold) and the manager's approval are the same for both
versions (CLAUDE.md rules 4, 5 and 9). Raising the candidate's weight is always an explicit action.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.canary import CANDIDATE, STABLE, AiVersion, pick_arm
from core.ai.prompts import PROMPT_VERSION, PROMPTS
from core.audit import record
from core.config import get_settings
from database.models import AiRollout, TenantSettings

logger = logging.getLogger(__name__)


class RolloutError(ValueError):
    """The requested canary change is not allowed."""


@dataclass(frozen=True)
class Resolved:
    arm: str  # "stable" | "candidate"
    version: AiVersion
    rollout_id: uuid.UUID | None


def default_model_for(session: Session, tenant_id: uuid.UUID) -> str:
    """The office's primary model, or the system default when none was chosen."""
    chosen = session.scalar(
        select(TenantSettings.llm_model_primary).where(TenantSettings.tenant_id == tenant_id)
    )
    return chosen or get_settings().llm_model_primary_default


def get_rollout(session: Session, tenant_id: uuid.UUID) -> AiRollout | None:
    return session.scalar(select(AiRollout).where(AiRollout.tenant_id == tenant_id))


def stable_version(row: AiRollout | None, default_model: str) -> AiVersion:
    prompt = (row.stable_prompt_version if row else None) or PROMPT_VERSION
    if prompt not in PROMPTS:  # a pinned version this code no longer ships
        logger.warning("stable prompt %s unknown; using %s", prompt, PROMPT_VERSION)
        prompt = PROMPT_VERSION
    return AiVersion(prompt, (row.stable_model if row else None) or default_model)


def candidate_version(row: AiRollout, stable: AiVersion) -> AiVersion | None:
    if row.candidate_prompt_version is None and row.candidate_model is None:
        return None
    return AiVersion(
        row.candidate_prompt_version or stable.prompt_version, row.candidate_model or stable.model
    )


def resolve_version(
    session: Session, tenant_id: uuid.UUID, request_id: uuid.UUID, *, default_model: str
) -> Resolved:
    """Version for this request. No rollout, weight 0 or reverted → always the stable one."""
    row = get_rollout(session, tenant_id)
    stable = stable_version(row, default_model)
    if row is None or row.estado != "ativo" or row.weight_bp <= 0:
        return Resolved(STABLE, stable, row.id if row else None)
    candidate = candidate_version(row, stable)
    if candidate is None or candidate.prompt_version not in PROMPTS:
        if candidate is not None:
            logger.warning("candidate prompt %s unknown; serving stable", candidate.prompt_version)
        return Resolved(STABLE, stable, row.id)
    arm = pick_arm(request_id, row.weight_bp, salt=candidate.key)
    return Resolved(arm, candidate if arm == CANDIDATE else stable, row.id)


def start_canary(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    actor: str,
    candidate_prompt_version: str | None = None,
    candidate_model: str | None = None,
    weight_bp: int = 500,
    max_error_rate: Decimal = Decimal("0.0500"),
    min_sample: int = 20,
    default_model: str,
) -> AiRollout:
    """Create/replace the canary (also the explicit way to re-arm one that was rolled back)."""
    if candidate_prompt_version is None and candidate_model is None:
        raise RolloutError("informe a versão de prompt e/ou o modelo candidato")
    if not 0 < weight_bp <= 10_000:
        raise RolloutError("peso deve estar entre 1 e 10000 (pontos-base)")
    if min_sample < 1 or not Decimal(0) < max_error_rate <= Decimal(1):
        raise RolloutError("limite de erro ou amostra mínima inválidos")
    if candidate_prompt_version is not None and candidate_prompt_version not in PROMPTS:
        raise RolloutError(f"versão de prompt desconhecida: {candidate_prompt_version}")
    row = get_rollout(session, tenant_id)
    stable = stable_version(row, default_model)
    candidate = AiVersion(
        candidate_prompt_version or stable.prompt_version, candidate_model or stable.model
    )
    if candidate == stable:
        raise RolloutError("a candidata é igual à estável")
    if row is None:
        row = AiRollout(tenant_id=tenant_id)
        session.add(row)
    row.candidate_prompt_version = candidate_prompt_version
    row.candidate_model = candidate_model
    row.weight_bp = weight_bp
    row.max_error_rate = max_error_rate
    row.min_sample = min_sample
    row.estado = "ativo"
    row.iniciado_em = datetime.now(UTC)  # the error-rate window starts here
    row.revertido_em = None
    row.motivo_reversao = None
    session.flush()
    record(
        session, tenant_id=tenant_id, actor=actor, acao="ai_canary_started",
        entidade="ai_rollouts", entidade_id=row.id,
        detalhes={"estavel": stable.key, "candidata": candidate.key, "peso_bp": weight_bp,
                  "limite_erro": str(max_error_rate), "amostra_minima": min_sample},
    )  # fmt: skip
    return row


def set_weight(session: Session, tenant_id: uuid.UUID, *, actor: str, weight_bp: int) -> AiRollout:
    """Explicitly change the candidate's share. A reverted canary must be started again."""
    row = get_rollout(session, tenant_id)
    if row is None or candidate_version(row, stable_version(row, "")) is None:
        raise RolloutError("não há canary configurado")
    if row.estado != "ativo":
        raise RolloutError("o canary foi revertido; inicie-o de novo com start_canary")
    if not 0 <= weight_bp <= 10_000:
        raise RolloutError("peso deve estar entre 0 e 10000 (pontos-base)")
    old = row.weight_bp
    row.weight_bp = weight_bp
    record(
        session, tenant_id=tenant_id, actor=actor, acao="ai_canary_weight",
        entidade="ai_rollouts", entidade_id=row.id,
        detalhes={"de_bp": old, "para_bp": weight_bp},
    )  # fmt: skip
    return row
