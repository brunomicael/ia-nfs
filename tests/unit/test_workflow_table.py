import pytest

from core.workflow.machine import allowed_targets, can_transition
from core.workflow.states import ALL_STATES, CANCELLED, FINAL

VALID = [
    ("received", "processing"),
    ("processing", "needs_human"),
    ("processing", "awaiting_info"),
    ("processing", "awaiting_review"),
    ("awaiting_info", "awaiting_review"),
    ("awaiting_review", "rejected"), ("awaiting_review", "approved_emission"),
    ("approved_emission", "blocked_credentialing"), ("approved_emission", "emission_error"),
    ("approved_emission", "issued"),
    ("blocked_credentialing", "approved_emission"),
    ("emission_error", "awaiting_review"),
    ("issued", "ready_to_send"),
    ("ready_to_send", "sent"),
]  # fmt: skip


@pytest.mark.parametrize(("src", "dst"), VALID)
def test_every_lifecycle_transition_is_allowed(src: str, dst: str) -> None:
    assert can_transition(src, dst)


def test_only_the_lifecycle_transitions_exist_besides_cancellation() -> None:
    allowed = {(s, t) for s in ALL_STATES for t in ALL_STATES if can_transition(s, t)}
    assert allowed == set(VALID) | {(s, CANCELLED) for s in ALL_STATES - FINAL}


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        ("needs_human", "approved_emission"),
        ("needs_human", "awaiting_review"),
        ("received", "awaiting_review"),
        ("received", "approved_emission"),
        ("awaiting_review", "issued"),
        ("awaiting_review", "sent"),
        ("issued", "sent"),
        ("sent", "ready_to_send"),
        ("approved_emission", "awaiting_review"),
        ("processing", "processing"),
        ("received", "unknown_state"),
        ("unknown_state", "cancelled"),
    ],
)
def test_transitions_outside_the_lifecycle_are_refused(src: str, dst: str) -> None:
    assert not can_transition(src, dst)


@pytest.mark.parametrize("state", sorted(ALL_STATES - FINAL))
def test_any_non_final_state_can_be_cancelled(state: str) -> None:
    assert can_transition(state, "cancelled")


@pytest.mark.parametrize("state", sorted(FINAL))
def test_final_states_have_no_way_out(state: str) -> None:
    assert FINAL == {"rejected", "sent", "cancelled"}
    assert allowed_targets(state) == frozenset()


def test_allowed_targets_for_buttons() -> None:
    assert allowed_targets("awaiting_review") == {"rejected", "approved_emission", "cancelled"}
    assert allowed_targets("needs_human") == {"cancelled"}
