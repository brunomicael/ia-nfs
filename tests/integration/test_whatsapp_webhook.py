import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_dedup, get_job_queue
from core.config import get_settings
from database.models import Conversation, Message, ServiceRequest, Tenant
from modules.whatsapp.dedup import InMemoryDedupCache, RedisDedupCache
from modules.whatsapp.queue import FakeJobQueue
from modules.whatsapp.signature import compute_signature

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "whatsapp"
SECRET = "app-secret-de-teste"
VERIFY = "verify-token-de-teste"


class Env:
    def __init__(self, client: TestClient, engine: Engine, queue: FakeJobQueue) -> None:
        self.client, self.engine, self.queue = client, engine, queue

    def post(self, name: str, *, signature: str | None = "auto", raw: bytes | None = None):  # type: ignore[no-untyped-def]
        body = raw if raw is not None else (FIXTURES / f"{name}.json").read_bytes()
        headers = {"Content-Type": "application/json"}
        if signature == "auto":
            headers["X-Hub-Signature-256"] = compute_signature(SECRET, body)
        elif signature is not None:
            headers["X-Hub-Signature-256"] = signature
        return self.client.post("/webhooks/whatsapp", content=body, headers=headers)

    def count(self, model: type) -> int:
        with Session(self.engine) as s:
            return s.scalar(select(func.count()).select_from(model)) or 0


@pytest.fixture
def office(engine: Engine) -> None:
    with Session(engine) as s:
        s.add(Tenant(nome="Escritório", cnpj="11222333000181"))
        s.commit()


@pytest.fixture
def wa(
    app_client: TestClient, engine: Engine, office: None, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Env]:
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", VERIFY)
    get_settings.cache_clear()
    queue, cache = FakeJobQueue(), InMemoryDedupCache()
    app_client.app.dependency_overrides[get_job_queue] = lambda: queue  # type: ignore[attr-defined]
    app_client.app.dependency_overrides[get_dedup] = lambda: cache  # type: ignore[attr-defined]
    yield Env(app_client, engine, queue)
    get_settings.cache_clear()


# ---- GET verification ----


def test_verify_with_correct_token(wa: Env) -> None:
    r = wa.client.get("/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1234"})  # fmt: skip
    assert r.status_code == 200 and r.text == "1234"


@pytest.mark.parametrize(
    "params",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "1"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.verify_token": VERIFY},
        {},
    ],
)
def test_verify_rejects_bad_requests(wa: Env, params: dict[str, str]) -> None:
    assert wa.client.get("/webhooks/whatsapp", params=params).status_code == 403


def test_verify_rejects_when_token_not_configured(wa: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "")
    get_settings.cache_clear()
    r = wa.client.get("/webhooks/whatsapp", params={
        "hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})  # fmt: skip
    assert r.status_code == 403


# ---- POST authentication ----


@pytest.mark.parametrize(
    "signature", [None, "", "sha256=deadbeef", compute_signature("outro", b"x")]
)
def test_bad_signature_is_401_and_nothing_is_stored(wa: Env, signature: str | None) -> None:
    assert wa.post("text_message", signature=signature).status_code == 401
    assert (wa.count(Message), wa.count(Conversation), wa.queue.enqueued) == (0, 0, [])


def test_empty_app_secret_rejects_everything(wa: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "")
    get_settings.cache_clear()
    body = (FIXTURES / "text_message.json").read_bytes()
    r = wa.post("text_message", signature=compute_signature("", body))
    assert r.status_code == 401 and wa.count(Message) == 0


# ---- POST ingestion ----


def test_valid_message_is_stored_and_enqueued_without_creating_a_request(wa: Env) -> None:
    started = time.perf_counter()
    r = wa.post("text_message")
    assert r.status_code == 200 and time.perf_counter() - started < 1.0
    assert (wa.count(Message), wa.count(Conversation), wa.count(ServiceRequest)) == (1, 1, 0)
    with Session(wa.engine) as s:
        msg = s.scalars(select(Message)).one()
        assert (msg.wa_message_id, msg.direcao, msg.tipo) == ("wamid.TEXT1", "in", "text")
        assert msg.conteudo and "pintura" in msg.conteudo
        conv = s.scalars(select(Conversation)).one()
        assert conv.telefone == "+5531999999999" and conv.ultima_mensagem_em is not None
        assert wa.queue.enqueued == [msg.id]


def test_several_messages_in_one_payload(wa: Env) -> None:
    assert wa.post("multi_messages").status_code == 200
    assert wa.count(Message) == 2 and wa.count(Conversation) == 1 and len(wa.queue.enqueued) == 2


def test_duplicate_delivery_creates_one_message_and_one_job(wa: Env) -> None:
    assert wa.post("text_message").status_code == 200
    assert wa.post("text_message").status_code == 200
    assert wa.count(Message) == 1 and len(wa.queue.enqueued) == 1


def test_duplicate_is_idempotent_even_without_the_redis_shortcut(wa: Env) -> None:
    wa.client.app.dependency_overrides[get_dedup] = lambda: InMemoryDedupCache()  # type: ignore[attr-defined]
    wa.client.app.dependency_overrides[get_dedup] = lambda: type(  # type: ignore[attr-defined]
        "NoCache", (), {"seen": lambda s, i: False, "mark": lambda s, i: None}
    )()
    assert wa.post("text_message").status_code == 200
    assert wa.post("text_message").status_code == 200
    assert wa.count(Message) == 1  # the unique constraint is the source of truth


def test_simultaneous_deliveries_store_one_message(wa: Env) -> None:
    wa.client.app.dependency_overrides[get_dedup] = lambda: type(  # type: ignore[attr-defined]
        "NoCache", (), {"seen": lambda s, i: False, "mark": lambda s, i: None}
    )()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: wa.post("text_message").status_code, range(2)))
    assert results == [200, 200] and wa.count(Message) == 1


def test_enqueue_failure_returns_503_and_redelivery_recovers(wa: Env) -> None:
    wa.queue.fail = True
    assert wa.post("text_message").status_code == 503
    assert wa.count(Message) == 1 and wa.queue.enqueued == []
    wa.queue.fail = False
    assert wa.post("text_message").status_code == 200  # Meta retries
    assert wa.count(Message) == 1 and len(wa.queue.enqueued) == 1


def test_invalid_json_with_valid_signature_is_acknowledged(wa: Env) -> None:
    body = b"not json"
    r = wa.post("x", raw=body, signature=compute_signature(SECRET, body))
    assert r.status_code == 200 and wa.count(Message) == 0


def test_reaction_creates_nothing(wa: Env) -> None:
    assert wa.post("reaction_message").status_code == 200
    assert (wa.count(Message), wa.queue.enqueued) == (0, [])


def test_missing_office_is_503(
    app_client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    get_settings.cache_clear()
    queue = FakeJobQueue()
    app_client.app.dependency_overrides[get_job_queue] = lambda: queue  # type: ignore[attr-defined]
    app_client.app.dependency_overrides[get_dedup] = lambda: InMemoryDedupCache()  # type: ignore[attr-defined]
    env = Env(app_client, engine, queue)
    assert env.post("text_message").status_code == 503
    get_settings.cache_clear()


# ---- status events ----


def _outbound(wa: Env, status: str | None = None) -> None:
    with Session(wa.engine) as s:
        tenant = s.scalars(select(Tenant)).one()
        conv = Conversation(tenant_id=tenant.id, telefone="+5531999999999")
        s.add(conv)
        s.flush()
        s.add(Message(tenant_id=tenant.id, conversation_id=conv.id, wa_message_id="wamid.OUT1",
                      direcao="out", tipo="text", delivery_status=status))  # fmt: skip
        s.commit()


def _status(wa: Env) -> str | None:
    with Session(wa.engine) as s:
        return (
            s.scalars(select(Message).where(Message.wa_message_id == "wamid.OUT1"))
            .one()
            .delivery_status
        )


def test_status_advances_and_never_regresses(wa: Env) -> None:
    _outbound(wa, "sent")
    assert wa.post("status_delivered").status_code == 200 and _status(wa) == "delivered"
    assert wa.post("status_read").status_code == 200 and _status(wa) == "read"
    assert wa.post("status_sent").status_code == 200 and _status(wa) == "read"
    assert wa.post("status_failed").status_code == 200 and _status(wa) == "read"
    assert wa.queue.enqueued == [] and wa.count(ServiceRequest) == 0


def test_failed_status_is_recorded_when_not_read(wa: Env) -> None:
    _outbound(wa, "sent")
    wa.post("status_failed")
    assert _status(wa) == "failed"


def test_status_for_unknown_message_is_ignored(wa: Env) -> None:
    r = wa.post("status_delivered")
    assert r.status_code == 200
    assert (wa.count(Message), wa.count(ServiceRequest), wa.queue.enqueued) == (0, 0, [])


# ---- redis shortcut ----


def test_redis_dedup_cache_round_trip() -> None:
    cache = RedisDedupCache("redis://localhost:6379/0")
    key = f"test-{time.time_ns()}"
    assert cache.seen(key) is False
    cache.mark(key)
    assert cache.seen(key) is True
    from modules.whatsapp.dedup import PREFIX
    from modules.whatsapp.queue import _redis

    _redis("redis://localhost:6379/0").delete(PREFIX + key)


def test_redis_dedup_cache_is_best_effort_when_redis_is_down() -> None:
    cache = RedisDedupCache("redis://localhost:1/0")
    assert cache.seen("x") is False
    cache.mark("x")  # must not raise


def test_interactive_reply_is_stored_with_its_id_and_is_idempotent(wa: Env) -> None:
    assert wa.post("interactive_list_reply").status_code == 200
    assert wa.post("interactive_list_reply").status_code == 200  # the Meta redelivers
    assert wa.count(Message) == 1 and len(wa.queue.enqueued) == 1
    with Session(wa.engine) as s:
        message = s.scalars(select(Message)).one()
    assert message.tipo == "interactive" and message.conteudo == "1"
