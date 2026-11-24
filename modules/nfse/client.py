"""NfseClient: the only door to the national API (Produção Restrita)."""

from dataclasses import dataclass, field
from typing import Protocol

from modules.nfse.response_handler import (
    Authorized,
    NfseCommunicationError,
    SubmitResult,
    Unavailable,
)


@dataclass(frozen=True)
class NfseDocument:
    chave_acesso: str
    nfse_xml: str


class NfseClient(Protocol):
    def dps_exists(self, dps_id: str) -> bool:
        """True when an NFS-e was already generated for this DPS id (HEAD /dps/{id}).

        Raises ``NfseCommunicationError`` / ``NfseNotAuthorizedError`` instead of guessing.
        """
        ...

    def get_chave_by_dps(self, dps_id: str) -> str | None:
        """Access key of the NFS-e generated from this DPS (GET /dps/{id}), if retrievable."""
        ...

    def get_nfse(self, chave_acesso: str) -> NfseDocument:
        """The NFS-e XML by access key (GET /nfse/{chave})."""
        ...

    def submit(self, signed_xml: str) -> SubmitResult:
        """Send a signed DPS (POST /nfse). Only the emission module may call this."""
        ...


@dataclass
class FakeNfseClient:
    """Scriptable double. ``exists``/``chave``/``nfse`` may be values or exceptions to raise."""

    exists: bool | Exception = False
    chave: str | None | Exception = None
    nfse: NfseDocument | Exception | None = None
    submit_results: list[SubmitResult] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    sent: list[str] = field(default_factory=list)

    def dps_exists(self, dps_id: str) -> bool:
        self.calls.append(f"dps_exists:{dps_id}")
        if isinstance(self.exists, Exception):
            raise self.exists
        return self.exists

    def get_chave_by_dps(self, dps_id: str) -> str | None:
        self.calls.append(f"get_chave_by_dps:{dps_id}")
        if isinstance(self.chave, Exception):
            raise self.chave
        return self.chave

    def get_nfse(self, chave_acesso: str) -> NfseDocument:
        self.calls.append(f"get_nfse:{chave_acesso}")
        if isinstance(self.nfse, Exception):
            raise self.nfse
        if self.nfse is None:
            raise NfseCommunicationError("NFS-e não disponível no simulador")
        return self.nfse

    def submit(self, signed_xml: str) -> SubmitResult:
        self.calls.append("submit")
        self.sent.append(signed_xml)
        if not self.submit_results:
            return Unavailable("sem resposta roteirizada")
        return (
            self.submit_results.pop(0) if len(self.submit_results) > 1 else self.submit_results[0]
        )


def authorized(chave: str = "3106200" + "1" * 36, xml: str = "<NFSe/>") -> Authorized:
    """Test helper."""
    return Authorized(chave, xml, 201)
