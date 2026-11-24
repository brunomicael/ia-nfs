"""Audit trail writer (CLAUDE.md rule 6). Callers must not pass secrets in ``detalhes``."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from database.models import AuditLog


def record(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    actor: str,
    acao: str,
    entidade: str,
    entidade_id: uuid.UUID | str | None = None,
    detalhes: dict[str, Any] | None = None,
    resultado: str = "ok",
) -> AuditLog:
    entry = AuditLog(
        tenant_id=tenant_id,
        actor=actor,
        acao=acao,
        entidade=entidade,
        entidade_id=str(entidade_id) if entidade_id is not None else None,
        detalhes=detalhes,
        resultado=resultado,
    )
    session.add(entry)
    return entry
