"""Register the A1 certificate of a client (reference + validity only; no secret is stored).

Usage:
    uv run python -m scripts.register_certificate --client-cnpj 11222333000181 --ref cliente-silva
    uv run python -m scripts.register_certificate --client-cnpj ... --ref escritorio --procurador

The ``.pfx`` must already be in CERTS_DIR as ``<ref>.pfx`` with its password in ``<ref>.pass``
or in the NFSE_CERT_PASSWORD_<REF> variable. A certificate whose holder CNPJ differs from the
client's (the office signing as attorney) needs ``--procurador``.
"""

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.config import get_settings
from core.tenancy import get_office
from database.models import Client, ClientCredential
from database.session import make_engine
from modules.clients.validation import normalize_cnpj
from modules.nfse.certificates import CertificateUnavailableError, load_pfx


class RegistrationError(Exception):
    pass


def register_certificate(
    session: Session,
    *,
    client_cnpj: str,
    ref: str,
    certs_dir: Path,
    procurador: bool = False,
    environ: Mapping[str, str] | None = None,
) -> ClientCredential:
    try:
        cnpj = normalize_cnpj(client_cnpj)
    except ValueError as exc:
        raise RegistrationError(str(exc)) from exc
    office = get_office(session)
    client = session.scalar(
        select(Client).where(Client.tenant_id == office.id, Client.cnpj == cnpj)
    )
    if client is None:
        raise RegistrationError("cliente não encontrado para este CNPJ")
    try:
        loaded = load_pfx(certs_dir, ref, environ)
    except CertificateUnavailableError as exc:
        raise RegistrationError(str(exc)) from exc
    if loaded.cnpj != cnpj and not procurador:
        raise RegistrationError(
            "o CNPJ do certificado difere do cliente; use --procurador se o escritório "
            "assina por procuração"
        )

    for old in session.scalars(
        select(ClientCredential).where(
            ClientCredential.client_id == client.id, ClientCredential.ativo.is_(True)
        )
    ):
        old.ativo = False
    credential = ClientCredential(
        tenant_id=client.tenant_id,
        client_id=client.id,
        tipo="a1",
        referencia_segredo=ref,
        validade=loaded.not_after.date(),
        ativo=True,
    )
    session.add(credential)
    session.flush()
    record(
        session,
        tenant_id=client.tenant_id,
        actor="system",
        acao="certificate_registered",
        entidade="client_credentials",
        entidade_id=credential.id,
        detalhes={
            "ref": ref,
            "procurador": procurador,
            "validade": loaded.not_after.date().isoformat(),
            "cnpj_do_certificado_confere": loaded.cnpj == cnpj,
        },
    )
    return credential


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--client-cnpj", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--procurador", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        with Session(engine) as session:
            credential = register_certificate(
                session, client_cnpj=args.client_cnpj, ref=args.ref,
                certs_dir=Path(settings.certs_dir), procurador=args.procurador,
            )  # fmt: skip
            session.commit()
            print(f"certificate registered for client; valid until {credential.validade}")
    except RegistrationError as exc:
        sys.exit(f"register_certificate: {exc}")


if __name__ == "__main__":
    main()
