"""Rules 4/9 (CLAUDE.md): the AI never calculates tax nor touches the preview inputs."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def imports(folder: Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in folder.rglob("*.py"):
        names: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
            elif isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
        found[path.relative_to(ROOT).as_posix()] = names
    return found


def test_preview_and_rates_do_not_use_the_ai() -> None:
    for folder in ("modules/rtc", "modules/sn_rates"):
        for path, names in imports(ROOT / folder).items():
            assert not {n for n in names if n.startswith(("core.ai", "modules.requests"))}, path


def test_the_ai_does_not_reach_the_preview_or_the_rates() -> None:
    for folder in ("core/ai", "modules/requests"):
        for path, names in imports(ROOT / folder).items():
            bad = {n for n in names if n.startswith(("modules.rtc", "modules.sn_rates"))}
            assert not bad, (path, bad)


def test_the_dps_builder_never_reads_the_preview() -> None:
    for path, names in imports(ROOT / "modules/nfse").items():
        assert not {n for n in names if n.startswith(("modules.rtc", "modules.sn_rates"))}, path
