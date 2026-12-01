"""Readiness and procuration are informative: no fiscal flow may read them to decide or block."""

from pathlib import Path

from tests.unit.test_rtc_boundaries import ROOT, imports

READINESS = ("modules.readiness", "modules.procuration")
FLOWS = (
    "core/ai", "core/workflow", "modules/nfse", "modules/delivery", "modules/requests",
    "modules/review", "modules/rtc", "modules/danfse", "modules/whatsapp", "apps/worker",
)  # fmt: skip


def test_fiscal_flows_do_not_import_readiness_or_procuration() -> None:
    for folder in FLOWS:
        for path, names in imports(ROOT / folder).items():
            bad = {n for n in names if n.startswith(READINESS)}
            assert not bad, (path, bad)


def test_readiness_does_not_use_the_ai_or_write_workflow_state() -> None:
    for folder in ("modules/readiness", "modules/procuration"):
        for path, names in imports(ROOT / folder).items():
            bad = {
                n for n in names if n.startswith(("core.ai", "core.workflow", "modules.delivery"))
            }
            assert not bad, (path, bad)


def test_the_guard_actually_sees_imports(tmp_path: Path) -> None:
    sample = tmp_path / "a.py"
    sample.write_text("from modules.readiness import service\n")
    assert next(iter(imports_of(sample))).startswith("modules.readiness")


def imports_of(path: Path) -> set[str]:
    import ast

    return {
        n.module
        for n in ast.walk(ast.parse(path.read_text()))
        if isinstance(n, ast.ImportFrom) and n.module
    }
