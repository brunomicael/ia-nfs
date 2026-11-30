import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from core.security.passwords import hash_password
from database.models import AuditLog, Client, Tenant, User

PASSWORD = "senha-segura-123"
CLIENT_FORM = {
    "cnpj": "11.222.333/0001-81", "razao_social": "Pinturas Ltda",
    "regime_tributario": "simples_nacional", "municipio_ibge": "3106200", "uf": "MG",
    "nome_contato": "", "inscricao_municipal": "", "anexo_simples": "",
    "opcao_ibs_cbs": "nao_informado",
}  # fmt: skip


@pytest.fixture
def gestor(app_client: TestClient, engine: Engine) -> TestClient:
    with Session(engine) as s:
        t = Tenant(nome="E", cnpj="11222333000181")
        s.add(t)
        s.flush()
        s.add(User(tenant_id=t.id, nome="G", email="g@x.com",
                   hash_senha=hash_password(PASSWORD), papel="gestor"))  # fmt: skip
        s.add(User(tenant_id=t.id, nome="O", email="o@x.com",
                   hash_senha=hash_password(PASSWORD), papel="operador"))  # fmt: skip
        s.commit()
    login(app_client, "g@x.com")
    return app_client


def token(c: TestClient, path: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text)
    assert m
    return str(m[1])


def login(c: TestClient, email: str) -> None:
    r = c.post("/panel/login", data={"email": email, "password": PASSWORD,
               "csrf_token": token(c, "/panel/login")})  # fmt: skip
    assert r.status_code == 303


def post(c: TestClient, url: str, data: dict[str, str], form_page: str):  # type: ignore[no-untyped-def]
    return c.post(url, data={**data, "csrf_token": token(c, form_page)})


def create_client(c: TestClient) -> str:
    r = post(c, "/panel/clients/", CLIENT_FORM, "/panel/clients/new")
    assert r.status_code == 303
    return str(r.headers["location"].rsplit("/", 1)[1])


def test_invalid_cnpj_redisplays_form_with_error_and_data(gestor: TestClient) -> None:
    r = post(gestor, "/panel/clients/", {**CLIENT_FORM, "cnpj": "11.222.333/0001-82"},
             "/panel/clients/new")  # fmt: skip
    assert r.status_code == 422
    assert "dígitos verificadores incorretos" in r.text
    assert "Pinturas Ltda" in r.text  # other data preserved


def test_create_list_edit_and_deactivate_client(gestor: TestClient, engine: Engine) -> None:
    cid = create_client(gestor)
    assert "Pinturas Ltda" in gestor.get("/panel/clients/").text
    r = post(gestor, f"/panel/clients/{cid}/edit", {**CLIENT_FORM, "razao_social": "Nova Ltda"},
             f"/panel/clients/{cid}/edit")  # fmt: skip
    assert r.status_code == 303
    assert "Nova Ltda" in gestor.get(f"/panel/clients/{cid}").text
    post(gestor, f"/panel/clients/{cid}/deactivate", {}, f"/panel/clients/{cid}")
    with Session(engine) as s:
        assert s.scalars(select(Client)).one().situacao == "inativo"
        assert {"create", "update", "deactivate"} <= {
            a.acao for a in s.scalars(select(AuditLog).where(AuditLog.entidade == "clients"))
        }


def test_duplicate_cnpj_shows_error(gestor: TestClient) -> None:
    create_client(gestor)
    r = post(gestor, "/panel/clients/", CLIENT_FORM, "/panel/clients/new")
    assert r.status_code == 422 and "Já existe um cliente com este CNPJ" in r.text


def test_contact_flow_and_errors(gestor: TestClient) -> None:
    cid = create_client(gestor)
    page = f"/panel/clients/{cid}"
    ok = post(gestor, f"{page}/contacts", {"telefone": "(31) 99999-9999", "nome": "Ana",
              "autorizado_a_solicitar": "on"}, page)  # fmt: skip
    assert ok.status_code == 303
    assert "+5531999999999" in gestor.get(page).text
    dup = post(gestor, f"{page}/contacts", {"telefone": "31999999999"}, page)
    assert dup.status_code == 422 and "já está cadastrado" in dup.text
    bad = post(gestor, f"{page}/contacts", {"telefone": "abc"}, page)
    assert bad.status_code == 422 and "abc" in bad.text  # input preserved


def test_profile_flow_and_validation(gestor: TestClient) -> None:
    cid = create_client(gestor)
    form = f"/panel/clients/{cid}/profiles/new"
    data = {
        "nome": "Pintura",
        "palavras_chave": "pintura, tinta",
        "cod_servico_nacional": "07.02.01",
        "descricao_padrao": "Pintura predial",
        "aliquota_iss": "2,5",
        "ativo": "on",
    }
    ok = post(gestor, f"/panel/clients/{cid}/profiles", data, form)
    assert ok.status_code == 303
    assert "07.02.01" in gestor.get(f"/panel/clients/{cid}").text
    high = post(gestor, f"/panel/clients/{cid}/profiles", {**data, "aliquota_iss": "9"}, form)
    assert high.status_code == 422 and "entre 0 e 5" in high.text
    missing = post(
        gestor, f"/panel/clients/{cid}/profiles", {**data, "cod_servico_nacional": ""}, form
    )
    assert missing.status_code == 422 and "Campo obrigatório" in missing.text
    codes = {**data, "nome": "Pintura 2", "c_ativ_sn": "01", "c_class_trib": "000001"}
    assert post(gestor, f"/panel/clients/{cid}/profiles", codes, form).status_code == 303
    bad = post(gestor, f"/panel/clients/{cid}/profiles", {**codes, "c_class_trib": "12"}, form)
    assert bad.status_code == 422 and "6 dígitos da classificação tributária" in bad.text


def test_operador_cannot_use_client_screens(app_client: TestClient, gestor: TestClient) -> None:
    app_client.post("/panel/logout", data={"csrf_token": token(app_client, "/panel/")})
    login(app_client, "o@x.com")
    assert app_client.get("/panel/clients/").status_code == 403
    assert "Clientes" not in app_client.get("/panel/").text.split("<main>")[0]
