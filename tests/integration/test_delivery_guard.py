"""CLAUDE.md rule 1 as a test: only ``modules/delivery`` can reach the outbound WhatsApp client."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT_MODULE = "modules.whatsapp.client"
HTTP_CLIENT_MODULE = "modules.whatsapp.http_client"
PROTOCOL_NAME = f"{CLIENT_MODULE}.WhatsAppClient"  # typing only: calls are fenced separately
SEND_METHODS = {"send_text", "send_template", "send_document", "upload_media"}

# Files that may import the outbound client: the delivery module itself, the client's own package
# and the FastAPI dependency that builds the real client for the send endpoint.
IMPORT_ALLOWED = (
    ROOT / "modules" / "delivery",
    ROOT / "modules" / "whatsapp" / "client.py",
    ROOT / "modules" / "whatsapp" / "http_client.py",
    ROOT / "apps" / "api" / "deps" / "whatsapp.py",
)
# Files that may call the send operations.
CALL_ALLOWED = (
    ROOT / "modules" / "delivery" / "service.py",
    ROOT / "modules" / "delivery" / "automatic.py",
    ROOT / "modules" / "whatsapp" / "client.py",
    ROOT / "modules" / "whatsapp" / "http_client.py",
)


def _py_files() -> list[Path]:
    return [
        p
        for top in ("core", "modules", "apps", "scripts", "database")
        for p in (ROOT / top).rglob("*.py")
    ]


def _under(path: Path, allowed: tuple[Path, ...]) -> bool:
    return any(path == a or a in path.parents for a in allowed)


def _imports(tree: ast.AST) -> set[str]:
    """Fully qualified names imported by a module (``from m import n`` -> ``m.n``)."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.update(f"{node.module}.{a.name}" for a in node.names)
    return found


def _is_outbound(name: str) -> bool:
    if name == PROTOCOL_NAME:
        return False
    return name.startswith((CLIENT_MODULE, HTTP_CLIENT_MODULE))


def test_only_delivery_imports_the_outbound_client() -> None:
    offenders = []
    for path in _py_files():
        if _under(path, IMPORT_ALLOWED):
            continue
        if any(_is_outbound(n) for n in _imports(ast.parse(path.read_text()))):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, offenders


def test_only_delivery_calls_the_send_operations() -> None:
    offenders = []
    for path in _py_files():
        if _under(path, CALL_ALLOWED):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in SEND_METHODS:
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, offenders


def test_the_graph_api_host_lives_only_in_the_http_client() -> None:
    offenders = [
        str(p.relative_to(ROOT))
        for p in _py_files()
        if "graph.facebook.com" in p.read_text()
        and p != ROOT / "modules" / "whatsapp" / "http_client.py"
    ]
    assert not offenders, offenders


def test_send_to_client_is_called_only_from_the_review_service() -> None:
    """The panel/API reach it through the manager actions, never directly."""
    allowed = {
        ROOT / "modules" / "review" / "service.py",
        ROOT / "modules" / "delivery" / "service.py",
    }
    offenders = []
    for path in _py_files():
        if path in allowed:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                if name == "send_to_client":
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, offenders


# ---- the automatic path (menu automático, rule 1 exception) is fenced too --------------------


def _calls_in(path: Path) -> set[str]:
    return {
        node.func.attr
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }


def test_the_automatic_path_only_ever_sends_plain_text() -> None:
    """No document, no template, no media upload: only ``send_text`` with catalog text."""
    used = _calls_in(ROOT / "modules" / "delivery" / "automatic.py") & SEND_METHODS
    assert used == {"send_text"}


def test_send_automatic_accepts_no_free_text_or_document() -> None:
    import inspect

    from modules.delivery.automatic import send_automatic
    from modules.intake_flow.catalog import ALLOWED_PARAMS, AUTO_KINDS

    names = set(inspect.signature(send_automatic).parameters)
    assert not names & {"text", "body", "texto", "mensagem", "message", "document", "pdf", "media"}
    assert set(AUTO_KINDS) == {"menu", "coleta", "confirmacao_registro"}
    assert ALLOWED_PARAMS == {"nome", "servicos"}  # no amount, no document number, no key


def test_send_automatic_is_called_only_from_the_worker() -> None:
    allowed = {ROOT / "apps" / "worker" / "jobs.py"}
    offenders = []
    for path in _py_files():
        if path in allowed or path == ROOT / "modules" / "delivery" / "automatic.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", None))
                if name == "send_automatic":
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, offenders


def test_the_flow_module_never_touches_the_client_or_the_send_path() -> None:
    for path in (ROOT / "modules" / "intake_flow").rglob("*.py"):
        tree = ast.parse(path.read_text())
        assert not any(_is_outbound(n) for n in _imports(tree)), path
        assert not _calls_in(path) & SEND_METHODS, path
