"""Secrets vault: encrypted files outside PostgreSQL, addressed by an opaque reference.

Used for the office's Claude API key (step 4) and, later, for the A1 certificate (step 7).
The database keeps only the reference. Secret values are never logged.
"""

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken


class CredentialError(Exception):
    pass


class MasterKeyError(CredentialError):
    pass


class CredentialNotFoundError(CredentialError):
    pass


class CredentialStore(Protocol):
    def put(self, ref: str, secret: str) -> None: ...

    def get(self, ref: str) -> str: ...

    def delete(self, ref: str) -> None: ...


class FileCredentialStore:
    def __init__(self, directory: str | Path, master_key: str) -> None:
        if not master_key:
            raise MasterKeyError("CREDENTIAL_MASTER_KEY não configurada")
        try:
            self._fernet = Fernet(master_key.encode())
        except (ValueError, TypeError) as exc:
            raise MasterKeyError("CREDENTIAL_MASTER_KEY inválida (use uma chave Fernet)") from exc
        self._dir = Path(directory)

    def _path(self, ref: str) -> Path:
        # Hash the reference: no path traversal, nothing sensitive in file names.
        return self._dir / f"{hashlib.sha256(ref.encode()).hexdigest()}.enc"

    def put(self, ref: str, secret: str) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        token = self._fernet.encrypt(secret.encode())
        fd, tmp = tempfile.mkstemp(dir=self._dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(token)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._path(ref))  # atomic replace
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def get(self, ref: str) -> str:
        path = self._path(ref)
        if not path.exists():
            raise CredentialNotFoundError("segredo não encontrado")
        try:
            return self._fernet.decrypt(path.read_bytes()).decode()
        except InvalidToken as exc:
            raise CredentialError("não foi possível descriptografar o segredo") from exc

    def delete(self, ref: str) -> None:
        self._path(ref).unlink(missing_ok=True)


class InMemoryCredentialStore:
    """Test double."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def put(self, ref: str, secret: str) -> None:
        self._data[ref] = secret

    def get(self, ref: str) -> str:
        if ref not in self._data:
            raise CredentialNotFoundError("segredo não encontrado")
        return self._data[ref]

    def delete(self, ref: str) -> None:
        self._data.pop(ref, None)


def make_credential_store(master_key: str, directory: str) -> FileCredentialStore:
    return FileCredentialStore(directory, master_key)
