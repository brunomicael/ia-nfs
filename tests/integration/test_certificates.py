import datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, Client, ClientCredential, Tenant
from modules.nfse.certificates import (
    CertificateUnavailableError,
    env_password_name,
    load_certificate,
    load_pfx,
)
from scripts.register_certificate import RegistrationError, register_certificate
from tests.cert_factory import make_cert, write_pfx

PASSWORD = "senha-do-pfx"
CNPJ = "11222333000181"


def setup(session: Session, cnpj: str = CNPJ) -> Client:
    tenant = Tenant(nome="E", cnpj="11444777000161")
    session.add(tenant)
    session.flush()
    client = Client(
        tenant_id=tenant.id,
        cnpj=cnpj,
        razao_social="Pinturas",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
    )
    session.add(client)
    session.flush()
    return client


# ---- reading the .pfx ----


def test_valid_certificate_with_password_file(tmp_path: Path) -> None:
    write_pfx(tmp_path, "silva", make_cert(CNPJ))
    (tmp_path / "silva.pass").write_text(PASSWORD + "\n")
    loaded = load_pfx(tmp_path, "silva", environ={})
    assert loaded.cnpj == CNPJ and loaded.ref == "silva"
    assert loaded.not_after > datetime.datetime.now(datetime.UTC)
    assert PASSWORD not in repr(loaded) and "PRIVATE" not in repr(loaded)


def test_password_from_environment_and_cnpj_from_common_name(tmp_path: Path) -> None:
    write_pfx(tmp_path, "cliente-x", make_cert(CNPJ, as_cn=True))
    env = {env_password_name("cliente-x"): PASSWORD}
    assert env_password_name("cliente-x") == "NFSE_CERT_PASSWORD_CLIENTE_X"
    assert load_pfx(tmp_path, "cliente-x", environ=env).cnpj == CNPJ


def test_certificate_without_cnpj_loads_with_unknown_holder(tmp_path: Path) -> None:
    write_pfx(tmp_path, "anon", make_cert(None))
    assert load_pfx(tmp_path, "anon", environ={env_password_name("anon"): PASSWORD}).cnpj is None


def test_expired_certificate_is_refused_with_the_reason(tmp_path: Path) -> None:
    write_pfx(tmp_path, "old", make_cert(CNPJ, days_valid=10, start_offset_days=-400))
    with pytest.raises(CertificateUnavailableError) as exc:
        load_pfx(tmp_path, "old", environ={env_password_name("old"): PASSWORD})
    assert "vencido" in str(exc.value)


def test_wrong_password_never_leaks_the_password(tmp_path: Path) -> None:
    write_pfx(tmp_path, "silva", make_cert())
    with pytest.raises(CertificateUnavailableError) as exc:
        load_pfx(tmp_path, "silva", environ={env_password_name("silva"): "errada-123"})
    assert "senha incorreta" in str(exc.value)
    assert "errada-123" not in str(exc.value) and PASSWORD not in str(exc.value)


def test_missing_file_missing_password_and_bad_references(tmp_path: Path) -> None:
    with pytest.raises(CertificateUnavailableError, match="não encontrado"):
        load_pfx(tmp_path, "nao-existe", environ={})
    write_pfx(tmp_path, "silva", make_cert())
    with pytest.raises(CertificateUnavailableError, match="senha do certificado não configurada"):
        load_pfx(tmp_path, "silva", environ={})
    for bad in ("../etc/passwd", "a/b", "", ".", ".."):
        with pytest.raises(CertificateUnavailableError, match="inválida"):
            load_pfx(tmp_path, bad, environ={})


def test_a_non_certificate_file_is_unreadable(tmp_path: Path) -> None:
    (tmp_path / "lixo.pfx").write_bytes(b"not a pkcs12")
    with pytest.raises(CertificateUnavailableError, match="ilegível"):
        load_pfx(tmp_path, "lixo", environ={env_password_name("lixo"): PASSWORD})


# ---- the client's credential ----


def test_client_without_credential_or_with_inactive_one(session: Session, tmp_path: Path) -> None:
    client = setup(session)
    with pytest.raises(CertificateUnavailableError, match="sem certificado cadastrado"):
        load_certificate(session, client, tmp_path, environ={})
    session.add(ClientCredential(tenant_id=client.tenant_id, client_id=client.id, tipo="a1",
                                 referencia_segredo="silva", ativo=False))  # fmt: skip
    session.flush()
    with pytest.raises(CertificateUnavailableError, match="sem certificado cadastrado"):
        load_certificate(session, client, tmp_path, environ={})


def test_credential_with_a_past_validity_is_refused_before_touching_the_file(
    session: Session, tmp_path: Path
) -> None:
    client = setup(session)
    session.add(ClientCredential(tenant_id=client.tenant_id, client_id=client.id, tipo="a1",
                                 referencia_segredo="silva", ativo=True,
                                 validade=datetime.date(2020, 1, 1)))  # fmt: skip
    session.flush()
    with pytest.raises(CertificateUnavailableError, match="vencido"):
        load_certificate(session, client, tmp_path, environ={})


def test_active_credential_loads_the_certificate(session: Session, tmp_path: Path) -> None:
    client = setup(session)
    write_pfx(tmp_path, "silva", make_cert(CNPJ))
    register_certificate(session, client_cnpj=CNPJ, ref="silva", certs_dir=tmp_path,
                         environ={env_password_name("silva"): PASSWORD})  # fmt: skip
    loaded = load_certificate(
        session, client, tmp_path, environ={env_password_name("silva"): PASSWORD}
    )
    assert loaded.cnpj == CNPJ


# ---- registration script ----


def test_registration_stores_only_reference_and_validity(session: Session, tmp_path: Path) -> None:
    client = setup(session)
    write_pfx(tmp_path, "silva", make_cert(CNPJ))
    env = {env_password_name("silva"): PASSWORD}
    credential = register_certificate(session, client_cnpj="11.222.333/0001-81", ref="silva",
                                      certs_dir=tmp_path, environ=env)  # fmt: skip
    assert (credential.referencia_segredo, credential.ativo, credential.tipo) == (
        "silva",
        True,
        "a1",
    )
    assert credential.validade and credential.client_id == client.id
    row = " ".join(str(v) for v in vars(credential).values())
    assert PASSWORD not in row and "PRIVATE KEY" not in row
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "certificate_registered")).one()
    assert (
        log.detalhes and log.detalhes["procurador"] is False and PASSWORD not in str(log.detalhes)
    )


def test_registering_again_replaces_the_active_credential(session: Session, tmp_path: Path) -> None:
    client = setup(session)
    write_pfx(tmp_path, "v1", make_cert(CNPJ))
    write_pfx(tmp_path, "v2", make_cert(CNPJ))
    env = {env_password_name("v1"): PASSWORD, env_password_name("v2"): PASSWORD}
    register_certificate(session, client_cnpj=CNPJ, ref="v1", certs_dir=tmp_path, environ=env)
    register_certificate(session, client_cnpj=CNPJ, ref="v2", certs_dir=tmp_path, environ=env)
    rows = list(
        session.scalars(select(ClientCredential).where(ClientCredential.client_id == client.id))
    )
    assert sorted((r.referencia_segredo, r.ativo) for r in rows) == [("v1", False), ("v2", True)]


def test_a_certificate_of_another_cnpj_needs_the_procurador_flag(
    session: Session, tmp_path: Path
) -> None:
    setup(session)
    write_pfx(tmp_path, "office", make_cert("11444777000161"))
    env = {env_password_name("office"): PASSWORD}
    with pytest.raises(RegistrationError, match="--procurador"):
        register_certificate(
            session, client_cnpj=CNPJ, ref="office", certs_dir=tmp_path, environ=env
        )
    assert session.scalars(select(ClientCredential)).all() == []
    register_certificate(session, client_cnpj=CNPJ, ref="office", certs_dir=tmp_path,
                         procurador=True, environ=env)  # fmt: skip
    log = session.scalars(select(AuditLog).where(AuditLog.acao == "certificate_registered")).one()
    assert log.detalhes and log.detalhes["procurador"] is True
    assert log.detalhes["cnpj_do_certificado_confere"] is False


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"client_cnpj": "123"}, "CNPJ"),
        ({"client_cnpj": "11444777000161"}, "cliente não encontrado"),
        ({"ref": "ausente"}, "não encontrado"),
    ],
)
def test_registration_errors_write_nothing(
    session: Session, tmp_path: Path, kwargs: dict[str, str], fragment: str
) -> None:
    setup(session)
    args = {"client_cnpj": CNPJ, "ref": "silva", **kwargs}
    with pytest.raises(RegistrationError, match=fragment):
        register_certificate(
            session,
            client_cnpj=args["client_cnpj"],
            ref=args["ref"],
            certs_dir=tmp_path,
            environ={},
        )
    assert session.scalars(select(ClientCredential)).all() == []
