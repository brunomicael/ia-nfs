from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from core.config import Settings
from core.security.credentials import (
    CredentialError,
    CredentialNotFoundError,
    FileCredentialStore,
    InMemoryCredentialStore,
    MasterKeyError,
)

KEY = Fernet.generate_key().decode()


def test_round_trip_and_ciphertext_on_disk(tmp_path: Path) -> None:
    store = FileCredentialStore(tmp_path, KEY)
    store.put("llm/t1/anthropic", "sk-ant-segredo-123")
    assert store.get("llm/t1/anthropic") == "sk-ant-segredo-123"
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    content = files[0].read_bytes()
    assert b"sk-ant-segredo-123" not in content and b"llm/t1" not in files[0].name.encode()
    assert (files[0].stat().st_mode & 0o777) == 0o600


def test_missing_master_key_fails_without_creating_files(tmp_path: Path) -> None:
    target = tmp_path / "vault"
    with pytest.raises(MasterKeyError) as exc:
        FileCredentialStore(target, "").put("a", "b")
    assert "CREDENTIAL_MASTER_KEY" in str(exc.value)
    assert not target.exists()


def test_malformed_master_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(MasterKeyError):
        FileCredentialStore(tmp_path, "nao-e-fernet")
    assert list(tmp_path.iterdir()) == []


def test_wrong_master_key_fails_without_partial_content(tmp_path: Path) -> None:
    FileCredentialStore(tmp_path, KEY).put("ref", "valor-secreto")
    other = FileCredentialStore(tmp_path, Fernet.generate_key().decode())
    with pytest.raises(CredentialError) as exc:
        other.get("ref")
    assert "valor-secreto" not in str(exc.value)


def test_replace_and_delete(tmp_path: Path) -> None:
    store = FileCredentialStore(tmp_path, KEY)
    store.put("ref", "um")
    store.put("ref", "dois")
    assert store.get("ref") == "dois" and len(list(tmp_path.iterdir())) == 1
    store.delete("ref")
    with pytest.raises(CredentialNotFoundError):
        store.get("ref")
    store.delete("ref")  # idempotent


def test_reference_cannot_escape_the_directory(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    store = FileCredentialStore(vault, KEY)
    store.put("../../etc/passwd", "x")
    assert all(p.parent == vault for p in vault.iterdir())
    assert not (tmp_path / "etc").exists()


def test_in_memory_store() -> None:
    store = InMemoryCredentialStore()
    store.put("a", "b")
    assert store.get("a") == "b"
    store.delete("a")
    with pytest.raises(CredentialNotFoundError):
        store.get("a")


def test_new_settings_defaults_and_masking() -> None:
    s = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://u:p@h/d",
        credential_master_key="segredo-mestre",
    )
    assert (s.ai_group_window_seconds, s.llm_max_tokens) == (20, 4096)
    assert s.credentials_dir == "/data/credentials"
    assert "segredo-mestre" not in repr(s) + str(s.safe_summary())
