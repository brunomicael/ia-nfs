"""Create the single office, its settings and the first gestor (idempotent).

Usage: uv run python -m scripts.bootstrap_office
Reads OFFICE_NAME, OFFICE_CNPJ, OFFICE_GESTOR_NAME, OFFICE_GESTOR_EMAIL and optionally
OFFICE_GESTOR_PASSWORD. Without OFFICE_* it does nothing (exit code 0).
"""

import secrets
import sys
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import Settings, get_settings
from core.security.passwords import hash_password
from core.tenancy import MultipleOfficesError
from database.models import Tenant, TenantSettings, User
from database.session import make_engine


class OfficeConfigError(Exception):
    pass


@dataclass
class BootstrapResult:
    office: Tenant
    gestor: User
    created_office: bool
    created_gestor: bool


def is_configured(settings: Settings) -> bool:
    return bool(settings.office_name and settings.office_cnpj and settings.office_gestor_email)


def bootstrap_office(session: Session, settings: Settings, password: str) -> BootstrapResult:
    """Idempotent: never duplicates, never changes an existing gestor's password."""
    if not is_configured(settings):
        raise OfficeConfigError("Defina OFFICE_NAME, OFFICE_CNPJ e OFFICE_GESTOR_EMAIL")

    offices = list(session.scalars(select(Tenant)))
    if len(offices) > 1:
        raise MultipleOfficesError(len(offices))
    if offices and offices[0].cnpj != settings.office_cnpj:
        raise OfficeConfigError(
            "Já existe um escritório com CNPJ diferente de OFFICE_CNPJ; "
            "o MVP opera com um único escritório"
        )

    created_office = not offices
    office = offices[0] if offices else Tenant(nome=settings.office_name, cnpj=settings.office_cnpj)
    if created_office:
        session.add(office)
        session.flush()

    if session.scalar(select(TenantSettings).where(TenantSettings.tenant_id == office.id)) is None:
        session.add(
            TenantSettings(
                tenant_id=office.id,
                llm_provider=settings.llm_provider_default,
                llm_model_primary=settings.llm_model_primary_default,
                llm_model_fallback=settings.llm_model_fallback_default,
                llm_confidence_threshold=Decimal(str(settings.llm_confidence_threshold)),
            )
        )  # no API key: the office registers it in the panel (step 4)

    gestor = session.scalar(select(User).where(User.email == settings.office_gestor_email))
    created_gestor = gestor is None
    if gestor is None:
        gestor = User(
            tenant_id=office.id,
            nome=settings.office_gestor_name,
            email=settings.office_gestor_email,
            papel="gestor",
            hash_senha=hash_password(password),
        )
        session.add(gestor)
    session.flush()
    return BootstrapResult(office, gestor, created_office, created_gestor)


def main() -> None:
    settings = get_settings()
    if not is_configured(settings):
        print("bootstrap_office: OFFICE_* not set, skipping")
        return
    given = settings.office_gestor_password.get_secret_value()
    password = given or secrets.token_urlsafe(12)
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        with Session(engine) as session:
            result = bootstrap_office(session, settings, password)
            session.commit()
    except (OfficeConfigError, MultipleOfficesError) as exc:
        sys.exit(f"bootstrap_office: {exc}")
    office = "created" if result.created_office else "exists"
    gestor = "created" if result.created_gestor else "exists"
    print(f"bootstrap_office ok: office={office}, gestor={gestor} ({settings.office_gestor_email})")
    if result.created_gestor and not given:
        print(f"initial gestor password (shown only once): {password}")


if __name__ == "__main__":
    main()
