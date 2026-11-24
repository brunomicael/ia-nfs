"""Lifecycle states of a service request (CLAUDE.md section 10)."""

RECEIVED = "received"
PROCESSING = "processing"
NEEDS_HUMAN = "needs_human"
AWAITING_INFO = "awaiting_info"
AWAITING_REVIEW = "awaiting_review"
REJECTED = "rejected"
APPROVED_EMISSION = "approved_emission"
BLOCKED_CREDENTIALING = "blocked_credentialing"
EMISSION_ERROR = "emission_error"
ISSUED = "issued"
READY_TO_SEND = "ready_to_send"
SENT = "sent"
CANCELLED = "cancelled"

ALL_STATES = frozenset(
    {
        RECEIVED, PROCESSING, NEEDS_HUMAN, AWAITING_INFO, AWAITING_REVIEW, REJECTED,
        APPROVED_EMISSION, BLOCKED_CREDENTIALING, EMISSION_ERROR, ISSUED, READY_TO_SEND,
        SENT, CANCELLED,
    }
)  # fmt: skip
FINAL = frozenset({REJECTED, SENT, CANCELLED})

# Allowed moves. `cancelled` is reachable from every non-final state (see can_transition).
TRANSITIONS: dict[str, frozenset[str]] = {
    RECEIVED: frozenset({PROCESSING}),
    PROCESSING: frozenset({NEEDS_HUMAN, AWAITING_INFO, AWAITING_REVIEW}),
    NEEDS_HUMAN: frozenset(),
    AWAITING_INFO: frozenset({AWAITING_REVIEW}),
    AWAITING_REVIEW: frozenset({REJECTED, APPROVED_EMISSION}),
    APPROVED_EMISSION: frozenset({BLOCKED_CREDENTIALING, EMISSION_ERROR, ISSUED}),
    BLOCKED_CREDENTIALING: frozenset({APPROVED_EMISSION}),
    EMISSION_ERROR: frozenset({AWAITING_REVIEW}),
    ISSUED: frozenset({READY_TO_SEND}),
    READY_TO_SEND: frozenset({SENT}),
    REJECTED: frozenset(),
    SENT: frozenset(),
    CANCELLED: frozenset(),
}

# States in which the draft may still be corrected by the manager/operator.
EDITABLE_DRAFT_STATES = frozenset({AWAITING_INFO, AWAITING_REVIEW, EMISSION_ERROR})
