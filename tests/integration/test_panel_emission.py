import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from core.config import get_settings
from database.models import NfseEmission
from modules.documents.storage import FileDocumentStorage, save_document
from tests.integration.review_world import PASSWORD, World

CHAVE = "3106200" + "1" * 43


class Ctx:
    def __init__(self, client: TestClient, engine: Engine, root: Path) -> None:
        self.client = client
        storage = FileDocumentStorage(root)
        with Session(engine) as s:
            w = World(s)

            def emission(request, situacao: str, **kw) -> None:  # type: ignore[no-untyped-def]
                s.add(NfseEmission(tenant_id=w.tenant.id, request_id=request.id, draft_versao=1,
                                   dps_id="D" * 45, situacao=situacao, tentativas=2,
                                   erros=kw.pop("erros", []), **kw))  # fmt: skip

            self.blocked = w.request("blocked_credentialing")
            w.draft(self.blocked)
            emission(self.blocked, "blocked", mensagem="Certificado indisponível: sem certificado")
            self.error = w.request("emission_error", minutes=1)
            w.draft(self.error)
            emission(
                self.error,
                "rejected",
                http_status=400,
                erros=[{"codigo": "E0123", "descricao": "CNPJ inválido", "complemento": "prest"}],
            )
            self.issued = w.request("issued", minutes=2)
            w.draft(self.issued)
            emission(self.issued, "authorized", chave_acesso=CHAVE)
            self.doc = save_document(s, storage, self.issued, "nfse_xml", b"<NFSe/>",
                                     chave_acesso=CHAVE)  # fmt: skip
            self.review = w.request("awaiting_review", minutes=3)
            w.draft(self.review)
            s.commit()
            self.ids = {k: getattr(self, k).id for k in ("blocked", "error", "issued", "review")}
            self.doc_id = self.doc.id
            self.gestor, self.operador = w.gestor.email, w.operador.email

    def page(self, email: str, key: str) -> str:
        c = TestClient(self.client.app, follow_redirects=False)
        m = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/panel/login").text)
        assert m
        c.post("/panel/login", data={"email": email, "password": PASSWORD, "csrf_token": m[1]})
        return c.get(f"/panel/requests/{self.ids[key]}").text


@pytest.fixture
def ctx(
    app_client: TestClient, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Ctx:
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    get_settings.cache_clear()
    return Ctx(app_client, engine, tmp_path)


def test_blocked_credentialing_shows_the_reason_and_the_retry_button(ctx: Ctx) -> None:
    page = ctx.page(ctx.gestor, "blocked")
    assert "Emissão da NFS-e" in page and "Bloqueada" in page
    assert "sem certificado" in page and "Cadastre o certificado A1" in page
    assert "Tentar emitir novamente" in page and "/retry-emission" in page


def test_emission_error_lists_api_codes_in_readable_form(ctx: Ctx) -> None:
    page = ctx.page(ctx.gestor, "error")
    assert "Erros devolvidos pela API" in page and "E0123" in page and "CNPJ inválido" in page
    assert "(prest)" in page and "Rejeitada" in page and "Tentativas" in page
    assert "Tentar emitir novamente" not in page  # re-approval after editing, not a plain retry


def test_issued_shows_key_and_xml_download(ctx: Ctx) -> None:
    page = ctx.page(ctx.gestor, "issued")
    assert CHAVE in page and "Autorizada" in page
    assert f'href="/documents/{ctx.doc_id}"' in page and "NFS-e (XML)" in page
    assert "Tentar emitir novamente" not in page


def test_operator_sees_the_status_but_no_retry_button(ctx: Ctx) -> None:
    page = ctx.page(ctx.operador, "blocked")
    assert "Bloqueada" in page and "Tentar emitir novamente" not in page


def test_requests_without_emission_have_no_block(ctx: Ctx) -> None:
    assert "Emissão da NFS-e" not in ctx.page(ctx.gestor, "review")
