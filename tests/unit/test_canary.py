import uuid

import pytest

from core.ai.canary import CANDIDATE, STABLE, AiVersion, bucket, pick_arm


def ids(n: int) -> list[uuid.UUID]:
    return [uuid.UUID(int=i * 2654435761 % (1 << 128)) for i in range(1, n + 1)]


def test_the_same_request_always_gets_the_same_arm() -> None:
    rid = uuid.uuid4()
    assert len({pick_arm(rid, 3000, "s") for _ in range(50)}) == 1


def test_weight_zero_never_picks_the_candidate_and_full_weight_always_does() -> None:
    sample = [uuid.uuid4() for _ in range(500)]
    assert {pick_arm(r, 0, "s") for r in sample} == {STABLE}
    assert {pick_arm(r, 10_000, "s") for r in sample} == {CANDIDATE}


def test_split_converges_to_five_percent() -> None:
    n = 40_000
    share = sum(pick_arm(uuid.uuid4(), 500, "v2@m") == CANDIDATE for _ in range(n)) / n
    assert 0.04 <= share <= 0.06


@pytest.mark.parametrize("weight", [100, 2500, 5000, 9000])
def test_split_follows_the_configured_weight(weight: int) -> None:
    n = 20_000
    share = sum(pick_arm(uuid.uuid4(), weight, "salt") == CANDIDATE for _ in range(n)) / n
    assert abs(share - weight / 10_000) < 0.015


def test_a_different_candidate_samples_different_requests() -> None:
    sample = ids(2000)
    a = {r for r in sample if pick_arm(r, 5000, "v2@m") == CANDIDATE}
    b = {r for r in sample if pick_arm(r, 5000, "v3@m") == CANDIDATE}
    assert a != b


def test_raising_the_weight_only_adds_requests_to_the_candidate() -> None:
    sample = ids(2000)
    low = {r for r in sample if pick_arm(r, 500, "s") == CANDIDATE}
    high = {r for r in sample if pick_arm(r, 3000, "s") == CANDIDATE}
    assert low <= high  # nobody flips back to stable when the weight grows


def test_bucket_range_and_invalid_weight() -> None:
    assert all(0 <= bucket(r, "s") < 10_000 for r in ids(200))
    for bad in (-1, 10_001):
        with pytest.raises(ValueError):
            pick_arm(uuid.uuid4(), bad, "s")


def test_version_key() -> None:
    assert AiVersion("v2", "haiku").key == "v2@haiku"
