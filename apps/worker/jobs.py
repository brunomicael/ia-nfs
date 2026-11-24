"""Queue jobs. Imported by RQ through its dotted path (see modules.whatsapp.queue)."""

import uuid
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from core.config import get_settings
from database.session import make_engine, make_session_factory
from modules.requests.intake import process_inbound_message as intake


@lru_cache
def _factory(url: str) -> sessionmaker[Session]:
    return make_session_factory(make_engine(url))


def process_inbound_message(message_id: str) -> str | None:
    """Create the service request for a stored inbound message. Returns the request id."""
    factory = _factory(get_settings().database_url.get_secret_value())
    with factory() as session:
        request = intake(session, uuid.UUID(message_id))
        session.commit()
        return str(request.id) if request else None
