import threading
import uuid

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from database.models import Client, DpsSequence, Tenant
from modules.nfse.numbering import allocate_number


def make_client(session: Session, tenant: Tenant, cnpj: str) -> Client:
    client = Client(
        tenant_id=tenant.id,
        cnpj=cnpj,
        razao_social="C",
        regime_tributario="simples_nacional",
        municipio_ibge="3106200",
        uf="MG",
    )
    session.add(client)
    session.flush()
    return client


def test_first_number_is_one_and_numbers_are_consecutive(session: Session) -> None:
    tenant = Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    client = make_client(session, tenant, "11444777000161")
    numbers = [allocate_number(session, client) for _ in range(3)]
    assert [(n.serie, n.numero) for n in numbers] == [("1", 1), ("1", 2), ("1", 3)]
    row = session.scalars(select(DpsSequence)).one()
    assert row.ultimo_numero == 3 and row.tenant_id == tenant.id


def test_clients_and_series_are_independent(session: Session) -> None:
    tenant = Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    a = make_client(session, tenant, "11444777000161")
    b = make_client(session, tenant, "11222333000262")
    assert allocate_number(session, a).numero == 1
    assert allocate_number(session, a).numero == 2
    assert allocate_number(session, b).numero == 1
    other = allocate_number(session, a, serie="2")
    assert (other.serie, other.numero) == ("2", 1)
    assert allocate_number(session, a).numero == 3


def test_simultaneous_allocations_never_repeat(engine: Engine) -> None:
    with Session(engine) as s:
        tenant = Tenant(nome="E", cnpj="11222333000181")
        s.add(tenant)
        s.flush()
        client = make_client(s, tenant, "11444777000161")
        s.commit()
        client_id: uuid.UUID = client.id
    barrier = threading.Barrier(4)
    results: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        with Session(engine) as s:
            c = s.get(Client, client_id)
            assert c is not None
            barrier.wait()
            mine = []
            for _ in range(5):
                mine.append(allocate_number(s, c).numero)
                s.commit()  # each allocation is its own short transaction
            with lock:
                results.extend(mine)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == list(range(1, 21))
