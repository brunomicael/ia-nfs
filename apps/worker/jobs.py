"""Queue jobs. Imported by RQ through its dotted path (see modules.whatsapp.queue)."""

import os
import uuid
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from core.ai.provider import ProviderFactory, anthropic_provider_factory
from core.config import Settings, get_settings
from core.security.credentials import CredentialStore, make_credential_store
from core.workflow.states import RECEIVED
from database.session import make_engine, make_session_factory
from modules.documents.storage import FileDocumentStorage
from modules.nfse.certificates import LoadedCertificate
from modules.nfse.client import NfseClient
from modules.nfse.emission import EmissionContext
from modules.nfse.emission import emit_nfse as emission
from modules.nfse.http_client import HttpNfseClient
from modules.requests.analysis import analyze_request as analysis
from modules.requests.intake import process_inbound_message as intake
from modules.whatsapp.queue import JobQueue, RqJobQueue

# Replaceable in tests (the worker runs in-process with SimpleWorker).
PROVIDER_FACTORY: ProviderFactory = anthropic_provider_factory


class EmissionRetryError(Exception):
    """Transient failure talking to the API: RQ retries the job with backoff."""


def _http_client_factory(base_url: str) -> Callable[[LoadedCertificate], NfseClient]:
    def build(certificate: LoadedCertificate) -> NfseClient:
        return HttpNfseClient(base_url, certificate)

    return build


# Replaceable in tests: ``(settings) -> (LoadedCertificate -> NfseClient)``.
NFSE_CLIENT_FACTORY: Callable[[str], Callable[[LoadedCertificate], NfseClient]] = (
    _http_client_factory
)


@lru_cache
def _factory(url: str) -> sessionmaker[Session]:
    return make_session_factory(make_engine(url))


def get_queue(settings: Settings) -> JobQueue:
    return RqJobQueue(settings.redis_url.get_secret_value())


def get_store(settings: Settings) -> CredentialStore:
    return make_credential_store(
        settings.credential_master_key.get_secret_value(), settings.credentials_dir
    )


def process_inbound_message(message_id: str) -> str | None:
    """Create/extend the service request for a stored message and schedule its AI analysis."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    with factory() as session:
        request = intake(
            session, uuid.UUID(message_id), group_window_seconds=settings.ai_group_window_seconds
        )
        session.commit()
        if request is None:
            return None
        if request.status == RECEIVED:
            get_queue(settings).enqueue_analysis(request.id, settings.ai_group_window_seconds)
        return str(request.id)


def analyze_request(request_id: str) -> str:
    """Run the AI analysis of a ``received`` request once the grouping window has elapsed."""
    settings = get_settings()
    factory = _factory(settings.database_url.get_secret_value())
    with factory() as session:
        outcome = analysis(
            session,
            uuid.UUID(request_id),
            provider_factory=PROVIDER_FACTORY,
            store=get_store(settings),
            settings=settings,
        )
        session.commit()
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
    if outcome == "unavailable":
        raise EmissionRetryError("API indisponível; nova tentativa agendada")
    return outcome
