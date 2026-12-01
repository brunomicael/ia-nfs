"""Switches of the automatic menu (CLAUDE.md rule 1 exception): both must be on.

``AUTO_REPLIES_ENABLED`` (environment) is the master switch;
``tenant_settings.auto_replies_enabled`` is the office's own opt-in, changed only by a manager
and audited. Off means today's behavior: nothing is sent to a client without the manager.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.config import Settings
from database.models import TenantSettings, User

__all__ = ["AutoRepliesState", "auto_replies_active", "get_state", "set_enabled"]


@dataclass(frozen=True)
class AutoRepliesState:
    master_enabled: bool
    office_enabled: bool

    @property
    def active(self) -> bool:
        return self.master_enabled and self.office_enabled


def _row(session: Session, tenant_id: uuid.UUID) -> TenantSettings | None:
    return session.scalar(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id))


def get_state(session: Session, tenant_id: uuid.UUID, settings: Settings) -> AutoRepliesState:
    row = _row(session, tenant_id)
    return AutoRepliesState(
        master_enabled=settings.auto_replies_enabled,
        office_enabled=bool(row.auto_replies_enabled) if row else False,
    )


def auto_replies_active(session: Session, tenant_id: uuid.UUID, settings: Settings) -> bool:
    return get_state(session, tenant_id, settings).active


def set_enabled(
    session: Session, user: User, enabled: bool, settings: Settings
) -> AutoRepliesState:
    """Office opt-in. Caller guarantees the manager role (routers use ``require_gestor``)."""
    row = _row(session, user.tenant_id)
    if row is None:
        row = TenantSettings(tenant_id=user.tenant_id, llm_provider=settings.llm_provider_default)
        session.add(row)
        session.flush()
    previous = bool(row.auto_replies_enabled)
    row.auto_replies_enabled = enabled
    session.flush()
    record(session, tenant_id=user.tenant_id, actor=str(user.id), acao="auto_replies_toggled",
           entidade="tenant_settings", entidade_id=row.id,
           detalhes={"de": previous, "para": enabled,
                     "chave_geral": settings.auto_replies_enabled})  # fmt: skip
    return get_state(session, user.tenant_id, settings)
