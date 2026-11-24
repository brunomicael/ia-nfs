from decimal import Decimal

import pytest

from database.models import NfseDraft
from modules.review.service import build_snapshot, can_approve, suggest_question


def draft(dps: str | None = "<DPS/>", errors: list[str] | None = None) -> NfseDraft:
    return NfseDraft(
        valor=Decimal("1500.10"),
        dps_xml=dps,
        validation_errors=errors or [],
        versao=2,
        tomador={"nome": "João"},
    )


def test_can_approve_only_with_review_status_and_a_valid_dps() -> None:
    assert can_approve("awaiting_review", draft()) == (True, None)


@pytest.mark.parametrize(
    ("status", "d", "fragment"),
    [
        ("needs_human", draft(), "aguardando revisão"),
        ("approved_emission", draft(), "aguardando revisão"),
        ("awaiting_review", None, "rascunho"),
        ("awaiting_review", draft(dps=None), "DPS ainda não gerada"),
        ("awaiting_review", draft(dps=""), "DPS ainda não gerada"),
        ("awaiting_review", draft(errors=["campo X inválido"]), "campo X inválido"),
    ],
)
def test_can_approve_blocks_with_a_reason(status: str, d: NfseDraft | None, fragment: str) -> None:
    ok, reason = can_approve(status, d)
    assert ok is False and reason and fragment in reason


def test_suggested_question_by_missing_field() -> None:
    assert "valor da nota" in suggest_question(["amount"])
    assert "CPF ou CNPJ" in suggest_question(["tomador.documento"])
    many = suggest_question(["amount", "tomador.documento"])
    assert "1)" in many and "2)" in many
    assert "campo_x" in suggest_question(["campo_x"])
    assert suggest_question([]).startswith("Olá!")


def test_snapshot_is_exact_and_changes_with_the_draft() -> None:
    base = build_snapshot(draft())
    assert base["valor"] == "1500.10" and base["draft_versao"] == 2
    assert len(base["dps_sha256"]) == 64 and base["tomador"] == {"nome": "João"}
    assert build_snapshot(draft()) == base
    assert build_snapshot(draft(dps="<DPS>outra</DPS>")) != base
