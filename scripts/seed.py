"""Idempotent development seed on top of the single-office bootstrap.

Creates (via ``bootstrap_office``) the one office and its gestor, plus 1 operador and 5 clients
with contacts and invoice profiles. Without OFFICE_* variables a demo office is used.

Usage: uv run python -m scripts.seed          (APP_ENV must be 'dev')
Passwords come from SEED_PASSWORD; if unset a random one is generated and printed once.
SEED_CONTACT_PHONE gives the first client the tester's real WhatsApp number.

CBS/IBS preview (step 6b): the first client's profile gets FICTITIOUS cAtivSN/cClassTrib codes
(valid in the pinned calculator catalog) and FICTITIOUS Simples effective rates for the current
month. They exist only to demonstrate the preview and are flagged by a ``seed_dados_ficticios``
audit entry; real client data is pending (CLAUDE.md section 18, item 6).
"""

import os
import secrets
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.audit import record
from core.config import Settings, get_settings
from core.security.passwords import hash_password
from database.models import Client, ClientContact, InvoiceProfile, User
from database.session import make_engine
from modules.clients import service
from modules.clients.phone import normalize_phone
from modules.clients.schemas import ClientIn, ContactIn, ProfileIn
from modules.clients.validation import make_valid_cnpj
from modules.procuration.schemas import ProcurationIn
from modules.procuration.service import find_procuration, put_procuration
from modules.readiness.sources import load_seed_sources
from modules.sn_rates.schemas import SnRatesIn
from modules.sn_rates.service import find_rates, upsert_rates
from scripts.bootstrap_office import bootstrap_office

DEMO_CNPJ = make_valid_cnpj("000000000001")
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


# FICTITIOUS preview data (first client only): activity 07 = Anexo III services with ISS,
# cClassTrib 000001 = full taxation; rates are illustrative, not from any real PGDAS-D.
DEMO_C_ATIV_SN = "07"
DEMO_C_CLASS_TRIB = "000001"
DEMO_RATES_III = {"p_cbs": "2.3874", "p_ibs": "0.0263",
                  "sem_redistribuicao_iss": {"p_cbs": "2.3591", "p_ibs": "0.0260"}}  # fmt: skip


def current_month(today: date | None = None) -> date:
    return (today or datetime.now(ZoneInfo("America/Sao_Paulo")).date()).replace(day=1)


def _demo_preview_data(session: Session, gestor: User, client: Client, today: date | None) -> None:
    profile = session.scalar(
        select(InvoiceProfile).where(InvoiceProfile.client_id == client.id).limit(1)
    )
    changed = False
    if profile is not None and not (profile.c_ativ_sn and profile.c_class_trib):
        profile.c_ativ_sn, profile.c_class_trib = DEMO_C_ATIV_SN, DEMO_C_CLASS_TRIB
        changed = True
    month = current_month(today)
    if find_rates(session, client.tenant_id, client.id, month) is None:
        rates = SnRatesIn(competencia=month, anexos={"III": DEMO_RATES_III})
        upsert_rates(session, gestor, client.id, rates)
        changed = True
    if changed:
        details = {"ficticio": True, "competencia": month.strftime("%Y-%m"),
                   "c_ativ_sn": DEMO_C_ATIV_SN, "c_class_trib": DEMO_C_CLASS_TRIB}  # fmt: skip
        record(session, tenant_id=client.tenant_id, actor="system", acao="seed_dados_ficticios",
               entidade="clients", entidade_id=client.id, detalhes=details)  # fmt: skip
        session.flush()


# FICTITIOUS procurations to show every readiness state (client index -> kind).
DEMO_PROCURATIONS = {1: "ativa", 2: "expirada", 3: "pendente"}


def _demo_procuration(
    session: Session, gestor: User, client: Client, kind: str, today: date
) -> None:
    if find_procuration(session, client.tenant_id, client.id) is not None:
        return
    data = ProcurationIn(
        servicos=["PGDASD", "DAS", "PARCELAMENTO"] if kind == "ativa" else ["PGDASD"],
        validade=today + timedelta(days=365) if kind != "expirada" else today - timedelta(days=30),
        situacao="pendente" if kind == "pendente" else "ativa",
        verificada_em=None if kind == "pendente" else today,
        forma_verificacao="manual",
        observacao="Dado fictício de demonstração",
    )
    put_procuration(session, gestor, client.id, data)
    record(session, tenant_id=client.tenant_id, actor="system", acao="seed_procuracao_ficticia",
           entidade="client_procurations", entidade_id=client.id,
           detalhes={"ficticio": True, "situacao": kind})  # fmt: skip


def with_demo_defaults(settings: Settings) -> Settings:
    """Fill missing OFFICE_* values with the demo office (dev only)."""
    return settings.model_copy(
        update={
            "office_name": settings.office_name or "Escritório Demo",
            "office_cnpj": settings.office_cnpj or DEMO_CNPJ,
            "office_gestor_email": settings.office_gestor_email or GESTOR_EMAIL,
            "office_gestor_name": settings.office_gestor_name or "Gestor Demo",
        }
    )


def run(
    session: Session,
    password: str,
    *,
    settings: Settings,
    contact_phone: str | None = None,
    today: date | None = None,
) -> dict[str, int]:
    result = bootstrap_office(session, with_demo_defaults(settings), password)
    tenant, gestor = result.office, result.gestor
    today_date = today or datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    if not session.scalar(select(User).where(User.email == OPERADOR_EMAIL)):
        session.add(
            User(tenant_id=tenant.id, nome="Operador Demo", email=OPERADOR_EMAIL,
                 papel="operador", hash_senha=hash_password(password))
        )  # fmt: skip
        session.flush()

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
        if i == 1 and contact_phone:
            phone = normalize_phone(contact_phone)  # the tester's real WhatsApp number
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
        if i == 1:
            _demo_preview_data(session, gestor, client, today)
        if i in DEMO_PROCURATIONS:
            _demo_procuration(session, gestor, client, DEMO_PROCURATIONS[i], today_date)
    load_seed_sources(session, gestor)  # surveyed official sources, all still "to confirm"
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
    generated = not os.environ.get("SEED_PASSWORD")
    contact_phone = os.environ.get("SEED_CONTACT_PHONE") or None
    engine = make_engine(settings.database_url.get_secret_value())
    with Session(engine) as session:
        counts = run(session, password, settings=settings, contact_phone=contact_phone)
        session.commit()
    print(f"seed ok: {counts}")
    print(f"login: {with_demo_defaults(settings).office_gestor_email} / {OPERADOR_EMAIL}")
    if generated:
        print(f"password (shown once, only applied to newly created users): {password}")


if __name__ == "__main__":
    main()
