"""Declarative base and the columns shared by every table (CLAUDE.md section 7)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Connection, DateTime, ForeignKey, event, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.orm.mapper import Mapper


class Base(DeclarativeBase):
    pass


class StandardColumns:
    """id, tenant_id, created_at and updated_at (UTC) for every table."""

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def check_in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    """CHECK constraint restricting a column to a closed set of values."""
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


def set_tenant_self_reference(_mapper: Mapper[Any], _connection: Connection, target: Any) -> None:
    """A tenant row belongs to itself: tenants.tenant_id = tenants.id."""
    if target.id is None:
        target.id = uuid.uuid4()
    if getattr(target, "tenant_id", None) is None:
        target.tenant_id = target.id


def register_tenant_listener(tenant_cls: type) -> None:
    event.listen(tenant_cls, "before_insert", set_tenant_self_reference)
