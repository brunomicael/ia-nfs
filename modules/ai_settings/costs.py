"""Cost of AI calls per request, task (the request's intent) and tenant.

Cost uses the price in force on the call date (``config/pricing.yaml``). A call whose model has no
price is *unknown*: it is counted and flagged, never priced by guess.
"""

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.ai.pricing import PriceTable
from database.models import LlmCall, ServiceRequest

NO_REQUEST = "(sem solicitação)"
NO_INTENT = "(sem intenção)"


@dataclass(frozen=True)
class RequestCost:
    request_id: uuid.UUID | None
    task: str
    calls: int
    cost_usd: Decimal  # sum of the calls that have a price
    unknown_calls: int
    models: frozenset[str]
    latencies_ms: tuple[int, ...]

    @property
    def escalated(self) -> bool:
        return len(self.models) > 1


@dataclass(frozen=True)
class TaskReport:
    task: str
    requests: int
    calls: int
    cost_usd: Decimal
    unknown_calls: int
    avg_cost_usd: Decimal | None  # None when any call is unknown (average would be wrong)
    p95_latency_ms: int | None
    escalation_pct: Decimal


@dataclass(frozen=True)
class CostReport:
    tenant_id: uuid.UUID
    tasks: list[TaskReport] = field(default_factory=list)
    total_usd: Decimal = Decimal(0)
    total_brl: Decimal | None = None
    unknown_calls: int = 0


def call_cost_usd(table: PriceTable, call: LlmCall) -> Decimal | None:
    return table.cost_usd(
        call.model_id or call.modelo,
        call.input_tokens,
        call.output_tokens,
        call.created_at.date(),
    )


def percentile(values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile; ``None`` for no data."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def cost_by_request(
    session: Session,
    tenant_id: uuid.UUID,
    table: PriceTable,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[RequestCost]:
    stmt = (
        select(LlmCall, ServiceRequest.intent)
        .outerjoin(ServiceRequest, ServiceRequest.id == LlmCall.request_id)
        .where(LlmCall.tenant_id == tenant_id)
        .order_by(LlmCall.created_at, LlmCall.id)
    )
    if start is not None:
        stmt = stmt.where(LlmCall.created_at >= start)
    if end is not None:
        stmt = stmt.where(LlmCall.created_at < end)

    groups: dict[uuid.UUID | None, dict[str, object]] = {}
    for call, intent in session.execute(stmt):
        g = groups.setdefault(
            call.request_id,
            {
                "task": (intent or NO_INTENT) if call.request_id else NO_REQUEST,
                "calls": 0, "cost": Decimal(0), "unknown": 0,
                "models": set(), "lat": [],
            },
        )  # fmt: skip
        cost = call_cost_usd(table, call)
        g["calls"] = int(g["calls"]) + 1  # type: ignore[call-overload]
        if cost is None:
            g["unknown"] = int(g["unknown"]) + 1  # type: ignore[call-overload]
        else:
            g["cost"] = g["cost"] + cost  # type: ignore[operator]
        g["models"].add(call.modelo)  # type: ignore[attr-defined]
        if call.latencia_ms is not None:
            g["lat"].append(call.latencia_ms)  # type: ignore[attr-defined]
    return [
        RequestCost(
            rid, str(g["task"]), int(g["calls"]),  # type: ignore[call-overload]
            g["cost"], int(g["unknown"]),  # type: ignore[arg-type,call-overload]
            frozenset(g["models"]), tuple(g["lat"]),  # type: ignore[call-overload,arg-type]
        )
        for rid, g in groups.items()
    ]  # fmt: skip


def cost_report(
    session: Session,
    tenant_id: uuid.UUID,
    table: PriceTable,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> CostReport:
    rows = cost_by_request(session, tenant_id, table, start=start, end=end)
    by_task: dict[str, list[RequestCost]] = {}
    for row in rows:
        by_task.setdefault(row.task, []).append(row)

    tasks: list[TaskReport] = []
    for task in sorted(by_task):
        items = by_task[task]
        total = sum((i.cost_usd for i in items), Decimal(0))
        unknown = sum(i.unknown_calls for i in items)
        latencies = [ms for i in items for ms in i.latencies_ms]
        escalated = sum(1 for i in items if i.escalated)
        tasks.append(
            TaskReport(
                task=task,
                requests=len(items),
                calls=sum(i.calls for i in items),
                cost_usd=total,
                unknown_calls=unknown,
                avg_cost_usd=None
                if unknown
                else (total / len(items)).quantize(Decimal("0.000001")),
                p95_latency_ms=percentile(latencies, 95),
                escalation_pct=(Decimal(escalated) * 100 / len(items)).quantize(Decimal("0.1")),
            )
        )
    total_usd = sum((t.cost_usd for t in tasks), Decimal(0))
    return CostReport(
        tenant_id=tenant_id,
        tasks=tasks,
        total_usd=total_usd,
        total_brl=table.to_brl(total_usd),
        unknown_calls=sum(t.unknown_calls for t in tasks),
    )


# --- per version (canary) -----------------------------------------------------------------------
NOT_AN_ERROR = frozenset({"ok", "auth_error"})  # a rejected key says nothing about the version


@dataclass(frozen=True)
class VersionReport:
    arm: str  # "stable" | "candidate"
    prompt_version: str
    models: tuple[str, ...]
    calls: int
    errors: int
    error_rate: Decimal  # errors / calls
    cost_usd: Decimal
    unknown_calls: int
    cost_per_call_usd: Decimal | None  # None when any call has no price


def version_report(
    session: Session,
    tenant_id: uuid.UUID,
    table: PriceTable,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[VersionReport]:
    """Error rate and cost of each canary arm side by side (calls made without a canary are
    recorded with an arm too: ``stable``)."""
    stmt = select(LlmCall).where(LlmCall.tenant_id == tenant_id, LlmCall.rollout_arm.is_not(None))
    if start is not None:
        stmt = stmt.where(LlmCall.created_at >= start)
    if end is not None:
        stmt = stmt.where(LlmCall.created_at < end)

    groups: dict[tuple[str, str], list[LlmCall]] = {}
    for call in session.scalars(stmt):
        groups.setdefault((call.rollout_arm or "", call.prompt_version or ""), []).append(call)

    out: list[VersionReport] = []
    # stable first, then the candidate
    for (arm, prompt), calls in sorted(
        groups.items(), key=lambda kv: (kv[0][0] != "stable", kv[0][1])
    ):
        costs = [call_cost_usd(table, c) for c in calls]
        known = [c for c in costs if c is not None]
        unknown = len(costs) - len(known)
        errors = sum(1 for c in calls if c.status not in NOT_AN_ERROR)
        total = sum(known, Decimal(0))
        out.append(
            VersionReport(
                arm=arm,
                prompt_version=prompt,
                models=tuple(sorted({c.modelo for c in calls})),
                calls=len(calls),
                errors=errors,
                error_rate=(Decimal(errors) / len(calls)).quantize(Decimal("0.0001")),
                cost_usd=total,
                unknown_calls=unknown,
                cost_per_call_usd=None
                if unknown
                else (total / len(calls)).quantize(Decimal("1e-6")),
            )
        )
    return out
