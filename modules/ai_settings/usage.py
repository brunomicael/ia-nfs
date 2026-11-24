"""Monthly token usage (UTC) from ``llm_calls``: reports and the monthly cap."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import LlmCall


@dataclass(frozen=True)
class ModelUsage:
    modelo: str
    calls: int
    input_tokens: int
    output_tokens: int


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    end = (
        datetime(now.year + 1, 1, 1, tzinfo=UTC)
        if now.month == 12
        else datetime(now.year, now.month + 1, 1, tzinfo=UTC)
    )
    return start, end


def monthly_usage(
    session: Session, tenant_id: uuid.UUID, now: datetime | None = None
) -> list[ModelUsage]:
    start, end = month_bounds(now or datetime.now(UTC))
    rows = session.execute(
        select(
            LlmCall.modelo,
            func.count(),
            func.coalesce(func.sum(LlmCall.input_tokens), 0),
            func.coalesce(func.sum(LlmCall.output_tokens), 0),
        )
        .where(
            LlmCall.tenant_id == tenant_id,
            LlmCall.created_at >= start,
            LlmCall.created_at < end,
        )
        .group_by(LlmCall.modelo)
        .order_by(LlmCall.modelo)
    )
    return [ModelUsage(m, int(c), int(i), int(o)) for m, c, i, o in rows]


def monthly_tokens(session: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> int:
    return sum(u.input_tokens + u.output_tokens for u in monthly_usage(session, tenant_id, now))


def cap_reached(
    session: Session, tenant_id: uuid.UUID, cap: int | None, now: datetime | None = None
) -> bool:
    return cap is not None and monthly_tokens(session, tenant_id, now) >= cap
