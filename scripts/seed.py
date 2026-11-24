"""Idempotent development seed: 1 office, 1 gestor, 1 operador, 5 clients with profiles.

Usage: uv run python -m scripts.seed          (APP_ENV must be 'dev')
Passwords come from SEED_PASSWORD; if unset a random one is generated and printed once.
"""

import os
import secrets
import sys
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import get_settings
from core.security.passwords import hash_password
from database.models import Client, ClientContact, InvoiceProfile, Tenant, User
from database.session import make_engine
from modules.clients import service
from modules.clients.schemas import ClientIn, ContactIn, ProfileIn
from modules.clients.validation import make_valid_cnpj

TENANT_CNPJ = make_valid_cnpj("000000000001")
GESTOR_EMAIL = "gestor@demo.local"
OPERADOR_EMAIL = "operador@demo.local"

# (razao_social, cnpj base, municipio_ibge, uf, anexo, profiles[(nome, keywords, cod, iss, desc)])
CLIENTS = [
    ("Pinturas Silva Ltda", "112223330001", "3106200", "MG", "III",
     [("Serviço de pintura", ["pintura", "pintar", "tinta"], "07.02.01", "2.5",
       "Serviço de pintura de edificações")]),
    ("Contabilidade Souza ME", "112223330002", "3106200", "MG", "III",
     [("Consultoria contábil", ["contabilidade", "consultoria"], "17.19.01", "3.0",
       "Serviços de consultoria contábil")]),
    ("Design Studio Lima Ltda", "112223330003", "3550308", "SP", "III",
     [("Design gráfico", ["design", "logotipo", "arte"], "13.05.01", "2.9",
       "Serviços de design gráfico"),
      ("Criação de sites", ["site", "web"], "01.04.01", "2.9", "Desenvolvimento de sites")]),
    ("Clínica Bem Estar Ltda", "112223330004", "3304557", "RJ", "III",
     [("Consulta médica", ["consulta", "atendimento"], "04.01.01", "2.0",
       "Serviços médicos ambulatoriais")]),
    ("Transportes Rápido Ltda", "112223330005", "4106902", "PR", "III",
     [("Frete municipal", ["frete", "transporte", "entrega"], "16.01.01", "2.0",
       "Transporte municipal de cargas")]),
]  # fmt: skip


def _get_or_create_user(session: Session, tenant: Tenant, nome: str, email: str, papel: str,
                        password: str) -> tuple[User, bool]:  # fmt: skip
    user = session.scalar(select(User).where(User.email == email))
    if user:
        return user, False
    user = User(tenant_id=tenant.id, nome=nome, email=email, papel=papel,
                hash_senha=hash_password(password))  # fmt: skip
    session.add(user)
    session.flush()
    return user, True


def run(session: Session, password: str) -> dict[str, int]:
    tenant = session.scalar(select(Tenant).where(Tenant.cnpj == TENANT_CNPJ))
    if tenant is None:
        tenant = Tenant(nome="Escritório Demo", cnpj=TENANT_CNPJ)
        session.add(tenant)
        session.flush()
    gestor, _ = _get_or_create_user(
        session, tenant, "Gestor Demo", GESTOR_EMAIL, "gestor", password
    )
    _get_or_create_user(session, tenant, "Operador Demo", OPERADOR_EMAIL, "operador", password)

    for i, (razao, base, ibge, uf, anexo, profiles) in enumerate(CLIENTS, start=1):
        cnpj = make_valid_cnpj(base)
        client = session.scalar(
            select(Client).where(Client.tenant_id == tenant.id, Client.cnpj == cnpj)
        )
        if client is None:
            client = service.create_client(
                session, gestor,
                ClientIn(cnpj=cnpj, razao_social=razao, regime_tributario="simples_nacional",
                         municipio_ibge=ibge, uf=uf, anexo_simples=anexo, opcao_ibs_cbs="no_das"),
            )  # fmt: skip
        phone = f"+5531999990{i:03d}"
        if not session.scalar(select(ClientContact).where(ClientContact.telefone_e164 == phone)):
            contact = ContactIn(telefone=phone, nome="Contato", autorizado_a_solicitar=True)
            service.create_contact(session, gestor, client.id, contact)
        for nome, keywords, cod, iss, desc in profiles:
            exists = session.scalar(
                select(InvoiceProfile).where(
                    InvoiceProfile.client_id == client.id, InvoiceProfile.nome == nome
                )
            )
            if not exists:
                service.create_profile(
                    session, gestor, client.id,
                    ProfileIn(nome=nome, palavras_chave=keywords, cod_servico_nacional=cod,
                              descricao_padrao=desc, aliquota_iss=Decimal(iss)),
                )  # fmt: skip
    session.flush()
    return {
        "users": len(session.scalars(select(User)).all()),
        "clients": len(session.scalars(select(Client)).all()),
    }


def main() -> None:
    settings = get_settings()
    if settings.app_env != "dev":
        sys.exit("seed only runs with APP_ENV=dev")
    password = os.environ.get("SEED_PASSWORD") or secrets.token_urlsafe(12)
    generated = "SEED_PASSWORD" not in os.environ
    engine = make_engine(settings.database_url.get_secret_value())
    with Session(engine) as session:
        counts = run(session, password)
        session.commit()
    print(f"seed ok: {counts}")
    print(f"login: {GESTOR_EMAIL} / {OPERADOR_EMAIL}")
    if generated:
        print(f"password (shown once, only applied to newly created users): {password}")


if __name__ == "__main__":
    main()
