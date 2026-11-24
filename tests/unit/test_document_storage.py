import hashlib
import uuid
from pathlib import Path

import pytest

from modules.documents.storage import DocumentIntegrityError, FileDocumentStorage

T, R = uuid.uuid4(), uuid.uuid4()


def test_save_and_read_round_trip_with_hash(tmp_path: Path) -> None:
    storage = FileDocumentStorage(tmp_path)
    content = "<NFSe>conteúdo</NFSe>".encode()
    stored = storage.save(T, R, "nfse_xml", content)
    assert stored.sha256 == hashlib.sha256(content).hexdigest()
    assert stored.path.startswith(f"{T}/{R}/nfse_xml-") and stored.path.endswith(".xml")
    assert (tmp_path / stored.path).read_bytes() == content
    assert storage.read(stored.path, stored.sha256) == content


def test_every_save_gets_a_new_system_generated_name(tmp_path: Path) -> None:
    storage = FileDocumentStorage(tmp_path)
    a = storage.save(T, R, "dps_xml", b"a")
    b = storage.save(T, R, "dps_xml", b"a")
    assert a.path != b.path
    assert not list(tmp_path.rglob("*.tmp"))  # no leftovers


def test_unknown_type_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        FileDocumentStorage(tmp_path).save(T, R, "../../etc/passwd", b"x")


@pytest.mark.parametrize("path", ["../outside", "../../etc/passwd", "/etc/passwd", "a/../../b"])
def test_paths_that_escape_the_root_are_refused(tmp_path: Path, path: str) -> None:
    (tmp_path.parent / "outside").write_text("secret")
    with pytest.raises(DocumentIntegrityError):
        FileDocumentStorage(tmp_path / "root").read(path, "0" * 64)


def test_a_symlink_out_of_the_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    secret = tmp_path / "secret.xml"
    secret.write_bytes(b"x")
    (root / "link.xml").symlink_to(secret)
    with pytest.raises(DocumentIntegrityError):
        FileDocumentStorage(root).read("link.xml", hashlib.sha256(b"x").hexdigest())


def test_tampered_or_missing_files_fail_the_integrity_check(tmp_path: Path) -> None:
    storage = FileDocumentStorage(tmp_path)
    stored = storage.save(T, R, "nfse_xml", b"original")
    (tmp_path / stored.path).write_bytes(b"adulterado")
    with pytest.raises(DocumentIntegrityError, match="hash"):
        storage.read(stored.path, stored.sha256)
    (tmp_path / stored.path).unlink()
    with pytest.raises(DocumentIntegrityError, match="não encontrado"):
        storage.read(stored.path, stored.sha256)
