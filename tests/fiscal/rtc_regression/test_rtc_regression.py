"""Regression of the pinned Calculadora RTC – Simples Nacional (runs only with an explicit flag).

    docker run --rm --network ia-nfs_default -v "$PWD":/src -w /src \\
        -e RUN_RTC_REGRESSION=1 -e RTC_REGRESSION_URL=http://rtc-simples:8082 \\
        --entrypoint sh ia-nfs-api -c "pip install -q --target /tmp/pt pytest && \\
        PYTHONPATH=/tmp/pt python -m pytest -q -p no:cacheprovider tests/fiscal/rtc_regression"

(The API image has no dev dependencies, hence the throwaway pytest. ``RTC_SIMPLES_URL`` is not
used because the test suite clears every ``RTC_*`` variable to stay independent of ``.env``.)

Every recorded case is sent again and must produce the same HTTP status and output. A difference
after updating the calculator tag is exactly what to review before adopting it.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.fiscal.rtc_regression.record import CASES, CASES_DIR, call

FILES = sorted(CASES_DIR.glob("*.json"))
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_RTC_REGRESSION") != "1" or not os.environ.get("RTC_REGRESSION_URL"),
    reason="regressão contra o container: defina RUN_RTC_REGRESSION=1 e RTC_REGRESSION_URL",
)
URL = os.environ.get("RTC_REGRESSION_URL", "")


def test_there_are_at_least_five_recorded_cases() -> None:
    assert len(FILES) >= 5 and {f.stem for f in FILES} == set(CASES)


@pytest.mark.parametrize("path", FILES, ids=[f.stem for f in FILES])
def test_case_matches_the_recorded_output(path: Path) -> None:
    case: dict[str, Any] = json.loads(path.read_text())
    status, saida, _versions = call(URL, case["entrada"])
    assert status == case["status_http"], case["descricao"]
    assert saida == case["saida_esperada"], case["descricao"]
