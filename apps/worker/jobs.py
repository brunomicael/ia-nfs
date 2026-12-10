"""Queue jobs. Imported by RQ through its dotted path (see modules.whatsapp.queue)."""

import os
import uuid
from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from core.ai.faults import with_fault_injection
from core.ai.provider import ProviderFactory, anthropic_provider_factory
from core.audit import record
from core.config import Settings, get_settings
from core.security.credentials import CredentialStore, make_credential_store
from core.workflow.states import AWAITING_REVIEW, RECEIVED
from database.models import Client, ClientContact, Conversation, ServiceRequest
from database.session import make_engine, make_session_factory
from modules.ai_settings.rollback import check_all
from modules.danfse.client import DanfseClient
from modules.danfse.generation import DanfseContext
from modules.danfse.generation import generate_danfse as danfse_generation
from modules.danfse.http_client import HttpDanfseClient
from modules.delivery.automatic import AutoResult, send_automatic
from modules.delivery.client_factory import make_whatsapp_client
from modules.documents.storage import FileDocumentStorage
from modules.intake_flow.service import handle_inbound
from modules.nfse.certificates import LoadedCertificate
from modules.nfse.client import NfseClient
from modules.nfse.emission import EmissionContext
from modules.nfse.emission import emit_nfse as emission
from modules.nfse.http_client import HttpNfseClient
from modules.requests.analysis import analyze_request as analysis
from modules.review import service as review
from modules.rtc.calculator import RtcCalculator
from modules.rtc.http_client import SimplesNacionalRtcClient
from modules.rtc.preview import PreviewContext
from modules.rtc.preview import compute_preview as rtc_preview
from modules.whatsapp.client import WhatsAppClient
from modules.whatsapp.queue import EnqueueError, JobQueue, RqJobQueue

# Replaceable in tests (the worker runs in-process with SimpleWorker).
PROVIDER_FACTORY: ProviderFactory = anthropic_provider_factory
WHATSAPP_FACTORY: Callable[[Settings], WhatsAppClient] = make_whatsapp_client


class EmissionRetryError(Exception):
    """Transient failure talking to the API: RQ retries the job with backoff."""


class DanfseRetryError(Exception):
    """The DANFSe generator is unavailable: RQ retries the job with backoff."""


def _http_client_factory(base_url: str) -> Callable[[LoadedCertificate], NfseClient]:
    def build(certificate: LoadedCertificate) -> NfseClient:
        return HttpNfseClient(base_url, certificate)

    return build


# Replaceable in tests: ``(settings) -> (LoadedCertificate -> NfseClient)``.
NFSE_CLIENT_FACTORY: Callable[[str], Callable[[LoadedCertificate], NfseClient]] = (
    _http_client_factory
)


def _http_danfse_client(settings: Settings) -> DanfseClient | None:
    if not settings.danfse_url:
        return None
    return HttpDanfseClient(settings.danfse_url, settings.danfse_timeout_seconds)


# Replaceable in tests: ``(settings) -> DanfseClient | None`` (None = not configured).
DANFSE_CLIENT_FACTORY: Callable[[Settings], DanfseClient | None] = _http_danfse_client


def _http_rtc_calculator(settings: Settings) -> RtcCalculator | None:
    if not settings.rtc_simples_url:
        return None
    return SimplesNacionalRtcClient(settings.rtc_simples_url, settings.rtc_timeout_seconds)


# Replaceable in tests: ``(settings) -> RtcCalculator | None`` (None = not configured).
RTC_CALCULATOR_FACTORY: Callable[[Settings], RtcCalculator | None] = _http_rtc_calculator


@lru_cache
def _factory(url: str) -> sessionmaker[Session]:
    return make_session_factory(make_engine(url))


def get_queue(settings: Settings) -> JobQueue:
    return RqJobQueue(settings.redis_url.get_secret_value())


def get_store(settings: Settings) -> CredentialStore:
    return make_credential_store(
        settings.credential_master_key.get_secret_value(), settings.credentials_dir
    )


def _automatic_sender(settings: Settings) -> Callable[..., AutoResult]:
    """``send_automatic`` bound to a lazily created client: nothing is built unless it is used."""
    state: dict[str, WhatsAppClient] = {}

    def send(
        session: Session, conversation: Conversation, client: Client, contact: ClientContact,
        **kwargs: object,
    ) -> AutoResult:  # fmt: skip
        if "wa" not in state:
            state["wa"] = WHATSAPP_FACTORY(settings)
        return partial(send_automatic, wa=state["wa"], settings=settings)(
            session,
            conversation,
            client,
            contact,
            **kwargs,  # type: ignore[arg-type]
        )

    return send


def process_inbound_message(message_id: str) -> str | None:
    """Create/extend the service request for a stored message and schedule its next step.

    With the automatic menu on, a greeting or an answer of a guided flow is consumed here (the
    fenced ``send_automatic`` replies); everything else takes the regular path.
    """
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    with factory() as session:
        request = handle_inbound(
            session, uuid.UUID(message_id),
            group_window_seconds=settings.ai_group_window_seconds, settings=settings,
            send=_automatic_sender(settings),
        )  # fmt: skip
        session.commit()
        if request is None:
            return None
        queue = get_queue(settings)
        if request.status == RECEIVED:
            queue.enqueue_analysis(request.id, settings.ai_group_window_seconds)
        elif request.status == AWAITING_REVIEW:  # a guided request: informational CBS/IBS preview
            versao = review.valid_draft_versao(session, request)
            if versao is not None:
                review.start_rtc_preview(session, queue, request.id, versao)
        return str(request.id)


def analyze_request(request_id: str) -> str:
    """Run the AI analysis of a ``received`` request once the grouping window has elapsed."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    with factory() as session:
        outcome = analysis(
            session,
            uuid.UUID(request_id),
            provider_factory=with_fault_injection(
                PROVIDER_FACTORY,
                app_env=settings.app_env,
                rate=settings.fault_injection_rate,
                seed=settings.fault_injection_seed,
            ),
            store=get_store(settings),
            settings=settings,
        )
        session.commit()
        request = session.get(ServiceRequest, uuid.UUID(request_id))
        versao = review.valid_draft_versao(session, request) if request is not None else None
        if versao is not None:  # a valid DPS exists: queue the informational CBS/IBS preview
            review.start_rtc_preview(session, get_queue(settings), uuid.UUID(request_id), versao)
        return outcome


def emit_nfse(request_id: str) -> str:
    """Sign and transmit the approved DPS (Produção Restrita). Retried only when the API is down."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    context = EmissionContext(
        base_url=settings.nfse_base_url,
        certs_dir=Path(settings.certs_dir),
        client_factory=NFSE_CLIENT_FACTORY(settings.nfse_base_url),
        storage=FileDocumentStorage(settings.storage_dir),
        environ=os.environ,
        xsd_version=settings.nfse_xsd_version,
    )
    with factory() as session:
        outcome = emission(session, uuid.UUID(request_id), context)
        session.commit()
        if outcome == "authorized":
            _chain_danfse(session, settings, uuid.UUID(request_id))
    if outcome == "unavailable":
        raise EmissionRetryError("API indisponível; nova tentativa agendada")
    return outcome


def _chain_danfse(session: Session, settings: Settings, request_id: uuid.UUID) -> None:
    """Queue the DANFSe once the NFS-e is committed. Never raises: re-emitting is not an option."""
    try:
        get_queue(settings).enqueue_danfse(request_id)
    except EnqueueError:
        request = session.get(ServiceRequest, request_id)
        if request is None:
            return
        record(session, tenant_id=request.tenant_id, actor="system", acao="danfse_enqueue_failed",
               entidade="service_requests", entidade_id=request.id,
               detalhes={}, resultado="error")  # fmt: skip
        session.commit()


def generate_danfse(request_id: str) -> str:
    """Render the DANFSe of an issued NFS-e. Retried only when the generator is unavailable."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    context = DanfseContext(
        client=DANFSE_CLIENT_FACTORY(settings),
        storage=FileDocumentStorage(settings.storage_dir),
    )
    with factory() as session:
        outcome = danfse_generation(session, uuid.UUID(request_id), context)
        session.commit()
    if outcome == "unavailable":
        raise DanfseRetryError("Gerador de DANFSe indisponível; nova tentativa agendada")
    return outcome


def compute_rtc_preview(request_id: str, draft_versao: int) -> str:
    """Informational CBS/IBS preview of one draft version. Never changes the DPS or the status."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    context = PreviewContext(calculator=RTC_CALCULATOR_FACTORY(settings))
    with factory() as session:
        outcome = rtc_preview(session, uuid.UUID(request_id), int(draft_versao), context)
        session.commit()
    return outcome


def check_canary() -> list[str]:
    """Roll back every AI canary whose candidate is over its error limit (on demand or by cron)."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    with factory() as session:
        results = [c.outcome for c in check_all(session)]
        session.commit()
        return results
