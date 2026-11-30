"""CLAUDE.md rule 1: nothing is ever sent to the client from the intake flow."""

import ast
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_dedup, get_job_queue
from core.config import get_settings
from database.models import (
    Client,
    ClientContact,
    Message,
    ServiceRequest,
    SnAliquotaEfetiva,
    Tenant,
)
from modules.danfse.generation import DanfseContext, generate_danfse
from modules.danfse.http_client import HttpDanfseClient
from modules.documents.storage import FileDocumentStorage, save_document
from modules.requests.intake import process_inbound_message
from modules.rtc.http_client import CALC_PATH, SimplesNacionalRtcClient
from modules.rtc.preview import PreviewContext, compute_preview
from modules.whatsapp.dedup import InMemoryDedupCache
from modules.whatsapp.queue import FakeJobQueue
from modules.whatsapp.signature import compute_signature
from tests.integration.review_world import World

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "whatsapp"
SECRET = "segredo-de-teste"
FLOWS = ["text_message", "unknown_sender", "image_message", "audio_message", "status_read"]


@pytest.mark.parametrize("name", FLOWS)
def test_no_http_request_leaves_the_system(
    app_client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    get_settings.cache_clear()
    with Session(engine) as s:
        tenant = Tenant(nome="E", cnpj="11222333000181")
        s.add(tenant)
        s.flush()
        client = Client(
            tenant_id=tenant.id,
            cnpj="11444777000161",
            razao_social="C",
            regime_tributario="simples_nacional",
            municipio_ibge="3106200",
            uf="MG",
        )
        s.add(client)
        s.flush()
        s.add(
            ClientContact(
                tenant_id=tenant.id,
                client_id=client.id,
                telefone_e164="+5531999999999",
                autorizado_a_solicitar=True,
            )
        )
        s.commit()

    queue = FakeJobQueue()
    app_client.app.dependency_overrides[get_job_queue] = lambda: queue  # type: ignore[attr-defined]
    app_client.app.dependency_overrides[get_dedup] = lambda: InMemoryDedupCache()  # type: ignore[attr-defined]
    body = (FIXTURES / f"{name}.json").read_bytes()
    assert json.loads(body)

    with respx.mock(assert_all_called=False) as router:  # no routes: any call would raise
        resp = app_client.post(
            "/webhooks/whatsapp",
            content=body,
            headers={"X-Hub-Signature-256": compute_signature(SECRET, body),
                     "Content-Type": "application/json"},
        )  # fmt: skip
        assert resp.status_code == 200
        with Session(engine) as s:
            for message_id in queue.enqueued:
                process_inbound_message(s, message_id)
            s.commit()
        assert router.calls.call_count == 0

    with Session(engine) as s:
        assert not s.scalars(select(Message).where(Message.direcao == "out")).all()
        assert s.scalars(select(ServiceRequest)).all() or name == "status_read"
    get_settings.cache_clear()


def test_respx_would_catch_an_outbound_call() -> None:
    """Sanity check of the detector used above."""
    with respx.mock(assert_all_called=False):
        with pytest.raises(respx.models.AllMockedAssertionError):
            httpx.post("https://graph.facebook.com/v20.0/PNID/messages", json={})


def test_intake_code_has_no_outbound_client() -> None:
    """The step-3 modules must not import HTTP clients nor reference the Graph API."""
    banned_imports = {"httpx", "requests", "aiohttp", "urllib3"}
    files = [*(ROOT / "modules" / "whatsapp").rglob("*.py"),
             *(ROOT / "modules" / "requests").rglob("*.py"),
             ROOT / "apps" / "api" / "routers" / "whatsapp.py",
             ROOT / "apps" / "worker" / "jobs.py"]  # fmt: skip
    # step 9: the outbound client lives in modules/whatsapp but is fenced by test_delivery_guard
    files = [f for f in files if f.name not in ("client.py", "http_client.py")]
    for path in files:
        source = path.read_text()
        assert "graph.facebook.com" not in source, path
        for node in ast.walk(ast.parse(source)):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            assert not banned_imports & set(names), (path, names)


def test_issued_to_ready_to_send_only_talks_to_the_danfse_generator(
    session: Session, tmp_path: Path
) -> None:
    """Step 8: generating the DANFSe and reaching ``ready_to_send`` sends nothing to the client."""
    nfse_xml = (ROOT / "tests/fixtures/nfse/nfse_autorizada.xml").read_bytes()
    dps_xml = (ROOT / "tests/fixtures/nfse/dps_valid.xml").read_bytes()
    storage = FileDocumentStorage(tmp_path)
    request = World(session).request("issued")
    save_document(session, storage, request, "dps_xml", dps_xml)
    save_document(session, storage, request, "nfse_xml", nfse_xml, chave_acesso="3" * 50)
    with respx.mock(assert_all_called=True) as router:  # any other host would raise
        route = router.post("http://danfse:8080/api/danfse").respond(
            200, content=b"%PDF-1.7 ok", headers={"Content-Type": "application/pdf"}
        )
        ctx = DanfseContext(HttpDanfseClient("http://danfse:8080"), storage)
        assert generate_danfse(session, request.id, ctx) == "generated"
        assert router.calls.call_count == 1
        assert route.calls.last.request.content == nfse_xml  # never the DPS
    session.refresh(request)
    assert request.status == "ready_to_send"
    assert not session.scalars(select(Message).where(Message.direcao == "out")).all()


def test_danfse_code_has_no_path_to_whatsapp() -> None:
    for path in (ROOT / "modules" / "danfse").rglob("*.py"):
        source = path.read_text()
        assert "graph.facebook.com" not in source, path
        assert "modules.whatsapp" not in source and "modules.delivery" not in source, path


def test_cbs_ibs_preview_only_talks_to_the_calculator(session: Session) -> None:
    """Step 6b: the preview calls only the calculator and sends nothing to the client."""
    dps = (ROOT / "tests/fixtures/nfse/dps_valid.xml").read_text().strip()
    w = World(session)
    w.profile.c_ativ_sn, w.profile.c_class_trib = "07", "000001"
    session.add(SnAliquotaEfetiva(tenant_id=w.tenant.id, client_id=w.client.id,
                                  competencia=date(2026, 11, 1),
                                  anexos={"III": {"pCBSSN": "2", "pIBSSN": "0.1"}}))  # fmt: skip
    request = w.request("awaiting_review")
    w.draft(request, dps=dps)
    with respx.mock(assert_all_called=True) as router:  # any other host would raise
        headers = {"x-calc-app-version": "1.0.2", "x-calc-db-version": "V0074"}
        router.post("http://rtc-simples:8082" + CALC_PATH).respond(
            200, json={"objetos": []}, headers=headers
        )
        ctx = PreviewContext(SimplesNacionalRtcClient("http://rtc-simples:8082"))
        assert compute_preview(session, request.id, 1, ctx) == "ok"
        assert router.calls.call_count == 1
    assert not session.scalars(select(Message).where(Message.direcao == "out")).all()
