"""Only core/workflow may assign a service request's status (CLAUDE.md section 10)."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("apps", "core", "modules", "database", "scripts")
ALLOWED = ROOT / "core" / "workflow"


def status_assignments(source: str) -> list[int]:
    """Line numbers of ``<anything>.status = ...`` (plain, annotated or augmented)."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Attribute) and target.attr == "status":
                lines.append(getattr(node, "lineno", 0))
    return lines


def test_detector_finds_direct_assignments() -> None:
    assert status_assignments('request.status = "x"\n') == [1]
    assert status_assignments("def f(r):\n    r.status += 'x'\n") == [2]
    assert status_assignments("x = obj.status\nstatus = 1\n") == []


def test_no_direct_status_writes_outside_the_state_machine() -> None:
    offenders = []
    for package in SCANNED:
        for path in (ROOT / package).rglob("*.py"):
            if ALLOWED in path.parents or "migrations" in path.parts:
                continue
            for line in status_assignments(path.read_text()):
                offenders.append(f"{path.relative_to(ROOT)}:{line}")
    assert not offenders, offenders


def test_the_state_machine_itself_does_write_status() -> None:
    machine = (ALLOWED / "machine.py").read_text()
    assert status_assignments(machine)  # sanity: the allowed location is the one that writes
