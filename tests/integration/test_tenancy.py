import pytest
from sqlalchemy.orm import Session

from core.tenancy import MultipleOfficesError, OfficeNotConfiguredError, get_office
from database.models import Tenant


def test_no_office_raises_with_guidance(session: Session) -> None:
    with pytest.raises(OfficeNotConfiguredError) as exc:
        get_office(session)
    assert "bootstrap_office" in str(exc.value)


def test_single_office_resolved_without_user(session: Session) -> None:
    session.add(Tenant(nome="Escritório", cnpj="11222333000181"))
    session.flush()
    assert get_office(session).nome == "Escritório"


def test_two_offices_is_a_configuration_error(session: Session) -> None:
    session.add_all(
        [Tenant(nome="A", cnpj="11222333000181"), Tenant(nome="B", cnpj="11444777000161")]
    )
    session.flush()
    with pytest.raises(MultipleOfficesError) as exc:
        get_office(session)
    assert "2" in str(exc.value)
