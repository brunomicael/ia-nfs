"""Informational CBS/IBS preview of one draft version (CLAUDE.md 9.3, F11).

Reads the draft's validated DPS and the registry, asks the calculator, and records the outcome in
``tax_calculations``. It never writes the draft, the DPS, approvals or the request status, and a
failure only records "indisponível"/"erro": the request flow is never blocked.
"""

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from database.models import Client, InvoiceProfile, NfseDraft, ServiceRequest, TaxCalculation
from modules.rtc.calculator import RtcCalculator, RtcResult
from modules.rtc.input_builder import build_input, dps_facts, missing_inputs
from modules.sn_rates.service import find_rates

Outcome = Literal["ignored", "ok", "erro", "indisponivel"]
CALCULADORA = "rtc-simples"


@dataclass(frozen=True)
class PreviewContext:
    calculator: RtcCalculator | None  # None when RTC_SIMPLES_URL is not set


def item_alerts(response: dict[str, Any] | None) -> list[str]:
    """Item states the manager must see: not calculated, input errors, technical failures."""
    alerts: list[str] = []
    for obj in (response or {}).get("objetos") or []:
        state = obj.get("estadoItem")
        motivo = (obj.get("motivoEstado") or {}).get("descricao")
        if state and state != "CALCULADO":
            alerts.append(f"Item {obj.get('nObj')}: {state}" + (f" — {motivo}" if motivo else ""))
        for err in obj.get("erros") or []:
            alerts.append(f"{err.get('code')}: {err.get('detail') or err.get('title')}")
    for aviso in ((response or {}).get("resolucaoAliquotas") or {}).get("avisos") or []:
        alerts.append(str(aviso))
    return alerts


def _store(
    session: Session,
    request: ServiceRequest,
    draft: NfseDraft,
    result: RtcResult,
    *,
    payload: dict[str, Any] | None,
    data_referencia: Any,
    alerts: list[str],
) -> TaxCalculation:
    if result.mensagem:
        alerts = [result.mensagem, *alerts]
    calc = TaxCalculation(
        tenant_id=request.tenant_id,
        request_id=request.id,
        draft_versao=draft.versao,
        calculadora=CALCULADORA,
        versao_app=result.versao_app,
        versao_base=result.versao_base,
        data_referencia=data_referencia,
        request_payload=payload,
        response_payload=result.response,
        status=result.status,
        alertas=alerts,
    )
    session.add(calc)
    session.flush()
    record(session, tenant_id=request.tenant_id, actor="system", acao="rtc_preview_recorded",
           entidade="service_requests", entidade_id=request.id,
           detalhes={"draft_versao": draft.versao, "status": result.status,
                     "motivo": result.mensagem, "http_status": result.http_status},
           resultado="ok" if result.status == "ok" else "error")  # fmt: skip
    return calc


def compute_preview(
    session: Session, request_id: uuid.UUID, draft_versao: int, ctx: PreviewContext
) -> Outcome:
    request = session.get(ServiceRequest, request_id)
    if request is None:
        return "ignored"
    draft = session.scalar(
        select(NfseDraft).where(
            NfseDraft.request_id == request.id, NfseDraft.versao == draft_versao
        )
    )
    if draft is None or not draft.dps_xml or draft.validation_errors:
        return "ignored"  # only a valid DPS gets a preview
    client = session.get(Client, request.client_id) if request.client_id else None
    profile = session.get(InvoiceProfile, draft.profile_id) if draft.profile_id else None
    if client is None or profile is None:
        return "ignored"

    facts = dps_facts(draft.dps_xml)
    rates = find_rates(session, request.tenant_id, client.id, facts.competencia)
    motivo = missing_inputs(
        regime_tributario=client.regime_tributario,
        c_ativ_sn=profile.c_ativ_sn,
        c_class_trib=profile.c_class_trib,
        rates_anexos=rates.anexos if rates else None,
        configured=ctx.calculator is not None,
    )
    if motivo is not None or ctx.calculator is None or rates is None:
        _store(session, request, draft, RtcResult("indisponivel", mensagem=motivo),
               payload=None, data_referencia=facts.competencia, alerts=[])  # fmt: skip
        return "indisponivel"

    payload, alerts = build_input(
        facts,
        operation_id=f"{request.id}-v{draft.versao}",
        c_ativ_sn=str(profile.c_ativ_sn),
        c_class_trib=str(profile.c_class_trib),
        opcao_ibs_cbs=client.opcao_ibs_cbs,
        fator_r=rates.fator_r,
        impedimento_sublimite=rates.impedimento_sublimite,
        rates_anexos=rates.anexos,
    )
    result = ctx.calculator.calculate(payload)
    _store(session, request, draft, result, payload=payload, data_referencia=facts.competencia,
           alerts=[*alerts, *item_alerts(result.response)])  # fmt: skip
    return result.status
