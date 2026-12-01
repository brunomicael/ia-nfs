"""Panel: procuration and readiness section in the client detail."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from tests.integration.test_panel_clients import create_client, gestor, post  # noqa: F401


def test_detail_shows_readiness_and_notice_without_procuration(gestor: TestClient) -> None:  # noqa: F811
    cid = create_client(gestor)
    html = gestor.get(f"/panel/clients/{cid}").text
    assert "Prontidão por fase" in html and "não garante aceitação pelo órgão" in html
    assert "Nenhuma procuração cadastrada" in html
    assert "Procuração ausente, pendente, revogada ou expirada" in html


def test_saving_procuration_shows_status_label_and_checklist(gestor: TestClient) -> None:  # noqa: F811
    cid = create_client(gestor)
    page = f"/panel/clients/{cid}"
    form = {"servicos": "PGDASD, DAS", "situacao": "ativa", "forma_verificacao": "manual",
            "validade": (date.today() + timedelta(days=30)).isoformat(),
            "verificada_em": date.today().isoformat()}  # fmt: skip
    assert post(gestor, f"{page}/procuration", form, page).status_code == 303
    html = gestor.get(page).text
    assert "<strong>ativa</strong>" in html and "Verificação: manual" in html
    assert "PGDASD, DAS" in html
    assert "verificação desatualizada" not in html


def test_expired_stale_and_invalid_input(gestor: TestClient) -> None:  # noqa: F811
    cid = create_client(gestor)
    page = f"/panel/clients/{cid}"
    old = (date.today() - timedelta(days=200)).isoformat()
    form = {"servicos": "PGDASD", "situacao": "ativa", "forma_verificacao": "manual",
            "validade": (date.today() - timedelta(days=1)).isoformat(),
            "verificada_em": old}  # fmt: skip
    post(gestor, f"{page}/procuration", form, page)
    html = gestor.get(page).text
    assert "<strong>expirada</strong>" in html and "verificação desatualizada" in html
    bad = post(gestor, f"{page}/procuration", {**form, "validade": "31/12/2099"}, page)
    assert bad.status_code == 422
    removed = post(gestor, f"{page}/procuration/delete", {}, page)
    assert removed.status_code == 303
    assert "Nenhuma procuração cadastrada" in gestor.get(page).text


def test_matrix_lists_clients_and_phases(gestor: TestClient) -> None:  # noqa: F811
    cid = create_client(gestor)
    html = gestor.get("/panel/readiness/").text
    assert "Pinturas Ltda" in html and f"/panel/clients/{cid}#prontidao" in html
    for title in (
        "Prévia RTC Simples",
        "RTC Regime Regular",
        "IBS/CBS na DPS",
        "Emissão em produção",
        "Declaração PGDAS-D",
        "Guias e parcelamentos",
    ):
        assert title in html
    assert "faltando" in html and "não garante aceitação pelo órgão" in html


def test_sources_load_confirm_and_gate_the_dps_phase(gestor: TestClient) -> None:  # noqa: F811
    import re

    cid = create_client(gestor)
    page = "/panel/readiness/"
    assert post(gestor, f"{page}sources/load-initial", {}, page).status_code == 303
    html = gestor.get(page).text
    assert "a confirmar" in html
    ids = re.findall(r"/panel/readiness/sources/([0-9a-f-]{36})/confirm", html)
    assert ids
    detail = gestor.get(f"/panel/clients/{cid}").text
    assert "Fonte oficial não confirmada" in detail
    for sid in ids:
        assert post(gestor, f"{page}sources/{sid}/confirm", {}, page).status_code == 303
    assert "confirmada em" in gestor.get(page).text
    assert "Fonte oficial não confirmada" not in gestor.get(f"/panel/clients/{cid}").text


def test_source_form_validates_and_operator_is_blocked(
    gestor: TestClient,  # noqa: F811
    app_client: TestClient,
) -> None:
    from tests.integration.test_panel_clients import login

    page = "/panel/readiness/"
    bad = post(gestor, f"{page}sources", {"assunto": "x", "url": "http://inseguro"}, page)
    assert bad.status_code == 422 and "https" in bad.text
    ok = post(gestor, f"{page}sources", {"assunto": "x", "url": "https://a.gov.br/x"}, page)
    assert ok.status_code == 303
    op = TestClient(app_client.app, follow_redirects=False)
    login(op, "o@x.com")
    assert op.get(page).status_code == 403
