"""Reproducible split between the stable and the candidate AI version (pure, no I/O).

The side is a function of the request id and the candidate's identity, never a random draw: the
same request always lands on the same side, and a different candidate samples different requests.
"""

import hashlib
import uuid
from dataclasses import dataclass

STABLE = "stable"
CANDIDATE = "candidate"
BASIS = 10_000  # weight is in basis points: 500 = 5%


@dataclass(frozen=True)
class AiVersion:
    prompt_version: str
    model: str

    @property
    def key(self) -> str:
        return f"{self.prompt_version}@{self.model}"


def bucket(request_id: uuid.UUID, salt: str) -> int:
    """0..9999, uniform over request ids."""
    digest = hashlib.sha256(f"{request_id}:{salt}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % BASIS


def pick_arm(request_id: uuid.UUID, weight_bp: int, salt: str) -> str:
    """``candidate`` for ``weight_bp``/10000 of the requests; weight 0 never picks it."""
    if not 0 <= weight_bp <= BASIS:
        raise ValueError("weight_bp deve estar entre 0 e 10000")
    return CANDIDATE if bucket(request_id, salt) < weight_bp else STABLE
