"""Offline validation of a DPS against the pinned official NFS-e XSDs.

One known defect of the official schema is patched IN MEMORY (never on disk): the pattern of
``TSSerieDPS`` uses ``^``/``$`` which XSD treats as literal text, rejecting every real series.
If the original text is not found (new schema release) loading fails loudly.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from lxml import etree

XSD_ROOT = Path(__file__).resolve().parents[2] / "resources" / "nfse" / "xsd"
ORIGINAL_SERIE_PATTERN = r'<xs:pattern value="^0{0,4}\d{1,5}$"/>'
PATCHED_SERIE_PATTERN = r'<xs:pattern value="0{0,4}[0-9]{1,5}"/>'
NAMESPACE = "http://www.sped.fazenda.gov.br/nfse"


class XsdPatchError(Exception):
    """The schema no longer contains the text the in-memory patch expects."""


@dataclass(frozen=True)
class XsdIssue:
    element: str | None  # local element name, e.g. "vServ"
    # pattern | maxLength | minLength | enumeration | missing | unexpected | malformed | other
    kind: str
    detail: str  # raw message (for logs/tests only; never shown to the manager)


def _patched_types(directory: Path, version: str) -> str:
    path = directory / f"tiposSimples_v{version}.xsd"
    text = path.read_text(encoding="utf-8")
    if ORIGINAL_SERIE_PATTERN not in text:
        raise XsdPatchError(
            "O XSD de tipos simples não contém o padrão original de 'serie' esperado pelo ajuste "
            f"({path.name}). O esquema mudou: revise resources/nfse/xsd/README.md."
        )
    return text.replace(ORIGINAL_SERIE_PATTERN, PATCHED_SERIE_PATTERN)


class _PatchingResolver(etree.Resolver):  # type: ignore[misc]
    def __init__(self, filename: str, content: str) -> None:
        super().__init__()
        self._filename, self._content = filename, content

    def resolve(self, url: str, pubid: str, context: object) -> object:
        if url.endswith(self._filename):
            return self.resolve_string(self._content, context)
        return None


def build_schema(directory: Path, version: str) -> etree.XMLSchema:
    types_name = f"tiposSimples_v{version}.xsd"
    patched = _patched_types(directory, version)  # fail early and explicitly
    parser = etree.XMLParser()
    parser.resolvers.add(_PatchingResolver(types_name, patched))
    document = etree.parse(str(directory / f"DPS_v{version}.xsd"), parser)
    return etree.XMLSchema(document)


@lru_cache
def get_schema(version: str = "1.01") -> etree.XMLSchema:
    return build_schema(XSD_ROOT / version, version)


_ELEMENT = re.compile(r"Element '(?:\{[^}]*\})?([^']+)'")
_EXPECTED = re.compile(r"Expected is \(\s*(?:\{[^}]*\})?(\w+)")


def _classify(message: str) -> tuple[str | None, str]:
    match = _ELEMENT.search(message)
    element = match.group(1) if match else None
    if "Missing child element" in message or "is not expected" in message:
        # libxml2 reports the element found out of place; what matters is the one it expected
        expected = _EXPECTED.search(message)
        if expected:
            return expected.group(1), "missing"
        return element, "unexpected"
    for facet in ("pattern", "maxLength", "minLength", "enumeration"):
        if f"[facet '{facet}']" in message:
            attr = re.search(r"attribute '([^']+)'", message)
            return (attr.group(1) if attr else element), facet
    return element, "other"


def validate_dps(xml: str, version: str = "1.01") -> list[XsdIssue]:
    """Structural validation. Returns no issues when the DPS is valid."""
    try:
        document = etree.fromstring(xml.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        return [XsdIssue(None, "malformed", str(exc))]
    schema = get_schema(version)
    if schema.validate(document):
        return []
    issues: list[XsdIssue] = []
    seen: set[tuple[str | None, str]] = set()
    for entry in schema.error_log:
        element, kind = _classify(entry.message)
        if (element, kind) in seen:
            continue
        seen.add((element, kind))
        issues.append(XsdIssue(element, kind, entry.message))
    return issues
