import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from core.config import get_settings
from modules.documents.storage import FileDocumentStorage, save_document
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(
        self, client: TestClient, engine: Engine, root: Path, mp: pytest.MonkeyPatch
    ) -> None:
        self.app, self.engine, self.root = client, engine, root
        mp.setenv("STORAGE_DIR", str(root))
        get_settings.cache_clear()
        storage = FileDocumentStorage(root)
        with Session(engine) as s:
            w = World(s)
            r = w.request("issued")
            self.xml = save_document(
                s,
                storage,
                r,
                "nfse_xml",
                b"<NFSe>ok</NFSe>",
                chave_acesso="3106200" + "1" * 36,
                origem="sefin_nacional",
            )
            self.pdf = save_document(s, storage, r, "danfse_pdf", b"%PDF-1.4 test")
            other = World(s, cnpj="11444777000161")
            foreign = save_document(s, storage, other.request("issued"), "nfse_xml", b"<x/>")
            s.commit()
            self.ids = {"xml": self.xml.id, "pdf": self.pdf.id, "foreign": foreign.id}
            self.gestor, self.operador = w.gestor.email, w.operador.email

    def session(self, email: str) -> TestClient:
        c = TestClient(self.app.app, follow_redirects=False)
        m = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/panel/login").text)
        assert m
        assert c.post("/panel/login", data={"email": email, "password": PASSWORD,
                                            "csrf_token": m[1]}).status_code == 303  # fmt: skip
        return c


@pytest.fixture
def ctx(
    app_client: TestClient, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Ctx]:
    yield Ctx(app_client, engine, tmp_path / "docs", monkeypatch)
    get_settings.cache_clear()


def test_operator_downloads_an_xml_of_their_office(ctx: Ctx) -> None:
    resp = ctx.session(ctx.operador).get(f"/documents/{ctx.ids['xml']}")
    assert resp.status_code == 200 and resp.content == b"<NFSe>ok</NFSe>"
    assert resp.headers["content-type"].startswith("application/xml")
    assert (
        "attachment" in resp.headers["content-disposition"]
        and "nfse_xml-3106200" in resp.headers["content-disposition"]
    )
    assert resp.headers["x-content-sha256"] == ctx.xml.sha256


def test_pdf_gets_its_own_content_type(ctx: Ctx) -> None:
    resp = ctx.session(ctx.gestor).get(f"/documents/{ctx.ids['pdf']}")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/pdf"


def test_requires_login_and_hides_other_offices(ctx: Ctx) -> None:
    anonymous = TestClient(ctx.app.app, follow_redirects=False)
    assert anonymous.get(f"/documents/{ctx.ids['xml']}").status_code == 401
    gestor = ctx.session(ctx.gestor)
    assert gestor.get(f"/documents/{ctx.ids['foreign']}").status_code == 404
    assert gestor.get("/documents/00000000-0000-0000-0000-000000000000").status_code == 404


def test_tampered_file_is_refused_with_an_integrity_error(ctx: Ctx) -> None:
    (ctx.root / ctx.xml.caminho).write_bytes(b"<NFSe>trocado</NFSe>")
    resp = ctx.session(ctx.gestor).get(f"/documents/{ctx.ids['xml']}")
    assert resp.status_code == 500 and "integridade" in resp.json()["detail"]
    assert b"trocado" not in resp.content


def test_danfse_can_be_shown_inline(ctx: Ctx) -> None:
    resp = ctx.session(ctx.operador).get(f"/documents/{ctx.ids['pdf']}?inline=1")
    assert resp.status_code == 200 and resp.content == b"%PDF-1.4 test"
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("inline;")
    plain = ctx.session(ctx.gestor).get(f"/documents/{ctx.ids['pdf']}")
    assert plain.headers["content-disposition"].startswith("attachment;")


def test_inline_is_ignored_for_xml(ctx: Ctx) -> None:
    resp = ctx.session(ctx.gestor).get(f"/documents/{ctx.ids['xml']}?inline=1")
    assert resp.status_code == 200 and resp.headers["content-disposition"].startswith("attachment;")


def test_inline_keeps_office_isolation_and_integrity(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    assert gestor.get(f"/documents/{ctx.ids['foreign']}?inline=1").status_code == 404
    (ctx.root / ctx.pdf.caminho).write_bytes(b"%PDF-1.4 trocado")
    resp = gestor.get(f"/documents/{ctx.ids['pdf']}?inline=1")
    assert resp.status_code == 500 and b"trocado" not in resp.content
