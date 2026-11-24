"""The only operations the AI pipeline may perform (CLAUDE.md section 8.3).

A closed list: there is no tool to emit a note, send a message, read a certificate or compute a
tax. The model never calls these directly; the pipeline does, through ``ToolRouter.call``.
"""

import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.workflow.machine import transition
from core.workflow.states import NEEDS_HUMAN
from database.models import Client, InvoiceProfile, NfseDraft, ServiceRequest
from modules.nfse.drafts import DEFAULT_XSD_VERSION, refresh_dps
from modules.requests.profiles import ProfileRef

TOOL_NAMES = (
    "get_client_profile",
    "get_invoice_profiles",
    "prepare_nfse_draft",
    "get_request_status",
    "flag_for_manager",
)


class UnknownToolError(Exception):
    pass


class ToolRouter:
    def __init__(
        self, session: Session, tenant_id: uuid.UUID, xsd_version: str = DEFAULT_XSD_VERSION
    ) -> None:
        self._session = session
        self._tenant_id = tenant_id
        self._xsd_version = xsd_version
        self._tools: dict[str, Callable[..., Any]] = {
            "get_client_profile": self._get_client_profile,
            "get_invoice_profiles": self._get_invoice_profiles,
            "prepare_nfse_draft": self._prepare_nfse_draft,
            "get_request_status": self._get_request_status,
            "flag_for_manager": self._flag_for_manager,
        }

    @staticmethod
    def names() -> tuple[str, ...]:
        return TOOL_NAMES

    def call(self, name: str, **kwargs: Any) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise UnknownToolError(f"ferramenta não permitida: {name}")
        return tool(**kwargs)

    # -- tools --------------------------------------------------------------------------

    def _get_client_profile(self, client_id: uuid.UUID) -> dict[str, str]:
        """Minimum client data for the prompt: no CNPJ, no fiscal history."""
        client = self._session.scalar(
            select(Client).where(Client.id == client_id, Client.tenant_id == self._tenant_id)
        )
        return {"nome": client.razao_social if client else ""}

    def _get_invoice_profiles(self, client_id: uuid.UUID) -> list[ProfileRef]:
        rows = self._session.scalars(
            select(InvoiceProfile)
            .where(
                InvoiceProfile.client_id == client_id,
                InvoiceProfile.tenant_id == self._tenant_id,
                InvoiceProfile.ativo.is_(True),
            )
            .order_by(InvoiceProfile.nome)
        )
        return [ProfileRef(p.id, p.nome, tuple(p.palavras_chave)) for p in rows]

    def _prepare_nfse_draft(
        self,
        request_id: uuid.UUID,
        profile_id: uuid.UUID,
        valor: Decimal,
        descricao: str,
        tomador: dict[str, Any] | None,
        competencia: date | None,
    ) -> NfseDraft:
        """Create or update the draft data. Never builds the DPS and never transmits."""
        draft = self._session.scalar(
            select(NfseDraft)
            .where(NfseDraft.request_id == request_id, NfseDraft.tenant_id == self._tenant_id)
            .order_by(NfseDraft.versao.desc())
        )
        if draft is None:
            draft = NfseDraft(tenant_id=self._tenant_id, request_id=request_id, versao=1)
            self._session.add(draft)
        draft.profile_id = profile_id
        draft.valor = valor
        draft.descricao = descricao
        draft.tomador = tomador
        draft.competencia = competencia
        self._session.flush()
        request = self._session.get(ServiceRequest, request_id)
        if request is not None:  # builds and validates the DPS; never signs or transmits
            refresh_dps(
                self._session, request, draft, actor="system", xsd_version=self._xsd_version
            )
        return draft

    def _get_request_status(self, request_id: uuid.UUID) -> str | None:
        request = self._session.get(ServiceRequest, request_id)
        return request.status if request and request.tenant_id == self._tenant_id else None

    def _flag_for_manager(self, request_id: uuid.UUID, reason: str) -> None:
        request = self._session.get(ServiceRequest, request_id)
        if request is not None and request.tenant_id == self._tenant_id:
            request.review_notes = reason
            transition(self._session, request, NEEDS_HUMAN, actor="system", reason=reason)
