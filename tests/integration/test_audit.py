from sqlalchemy.orm import Session

from core.audit import record
from database.models import AuditLog
from tests.integration.test_database import make_tenant


def test_record_persists_entry(session: Session) -> None:
    tenant = make_tenant(session)
    record(
        session, tenant_id=tenant.id, actor="system", acao="create", entidade="clients",
        entidade_id="abc", detalhes={"cnpj": "************81"},
    )  # fmt: skip
    session.commit()
    row = session.query(AuditLog).one()
    assert (row.actor, row.acao, row.entidade, row.entidade_id) == (
        "system", "create", "clients", "abc",
    )  # fmt: skip
    assert row.detalhes == {"cnpj": "************81"}
    assert row.resultado == "ok"
