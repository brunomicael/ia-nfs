"""X-Hub-Signature-256 validation for Meta webhooks."""

import hashlib
import hmac

PREFIX = "sha256="


def compute_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"{PREFIX}{digest}"


def is_valid_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Constant-time check; fails closed when the secret or the header is missing."""
    if not secret or not header:
        return False
    return hmac.compare_digest(compute_signature(secret, body), header.strip())
