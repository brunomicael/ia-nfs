"""(Re)record the CBS/IBS preview regression cases against the pinned calculator container.

Run from a container on the Compose network (``rtc-simples`` has no host port):

    docker run --rm --network ia-nfs_default -v "$PWD":/src -w /src \\
        -e RTC_SIMPLES_URL=http://rtc-simples:8082 \\
        ia-nfs-api python -m tests.fiscal.rtc_regression.record

Each case stores the input, the HTTP status and the output of the version that recorded it.
Re-record ONLY when deliberately moving to a new tag, after reading its release notes; the
diff of ``cases/*.json`` is the review of what changed. All data here is fictitious.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

CASES_DIR = Path(__file__).resolve().parent / "cases"
CALC_PATH = "/api/calculadora/observabilidade/simples-nacional/nao-assistido"
VOLATILE = ("timestamp", "instance")

III = {"pCBSSN": "2.3874", "pIBSSN": "0.0263",
       "semRedistribuicaoISS": {"pCBSSN": "2.3591", "pIBSSN": "0.0260"}}  # fmt: skip


def operation(
    *,
    data: str = "2027-01-15",
    c_ativ_sn: str = "07",
    reg: str | None = "1",
    impedimento: bool = False,
    anexo: dict[str, Any] | None = None,
    nbs: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {"numero": 1, "cAtivSN": c_ativ_sn, "cClassTrib": "000001",
                            "baseCalculo": "1500.00", "valorImpostoSeletivo": "0.00",
                            "tribISSQN": "1", "tpRetISSQN": "1"}  # fmt: skip
    if nbs:
        item["nbs"] = nbs
    op: dict[str, Any] = {
        "id": "regressao", "versao": "1.0.0", "data": data, "tpDoc": "91", "opSimpNac": "3",
        "regApTribSN": "1",
        "aliquotasEfetivas": {"impedimentoSublimite": impedimento, "anexoIII": anexo or III},
        "itens": [item],
    }  # fmt: skip
    if reg:
        op["regApIBSCBSSN"] = reg
    return op


CASES: dict[str, tuple[str, dict[str, Any]]] = {
    "01_anexo_iii_calculado": (
        "Serviço com ISS (atividade 07, Anexo III), IBS e CBS no DAS: item calculado",
        operation(),
    ),
    "02_atividade_inadmissivel_na_nfse": (
        "Atividade 01 (revenda de mercadorias) só admitida em NF-e/NFC-e: item não calculado",
        operation(c_ativ_sn="01"),
    ),
    "03_regime_regular": (
        "IBS e CBS pelo regime regular (regApIBSCBSSN 3): somente receita",
        operation(reg="3"),
    ),
    "04_impedimento_sublimite": (
        "Sublimite com IBS vazio e apuração SN_PLENO (regApIBSCBSSN 1): VSN-006 e aviso",
        operation(
            impedimento=True,
            anexo={
                "pCBSSN": "2.3874",
                "pIBSSN": None,
                "semRedistribuicaoISS": {"pCBSSN": "2.3591", "pIBSSN": None},
            },
        ),
    ),  # fmt: skip
    "05_nbs_desconhecido": (
        "NBS inexistente no catálogo: inconsistência de entrada VSN-050",
        operation(nbs="114051000"),
    ),
    "06_competencia_2026": (
        "Competência de 2026: NFS-e ainda não suportada pelo cálculo do Simples (422 VSN-015)",
        operation(data="2026-11-24"),
    ),
}


def normalize(body: Any) -> Any:
    if isinstance(body, dict):
        return {k: normalize(v) for k, v in body.items() if k not in VOLATILE}
    if isinstance(body, list):
        return [normalize(v) for v in body]
    return body


def call(base_url: str, entrada: dict[str, Any]) -> tuple[int, Any, dict[str, str]]:
    response = httpx.post(base_url.rstrip("/") + CALC_PATH, json=entrada, timeout=15)
    versions = {k: v for k, v in response.headers.items() if k.startswith("x-calc-")}
    return response.status_code, normalize(response.json()), versions


def main() -> int:
    base = os.environ.get("RTC_SIMPLES_URL", "")
    if not base:
        print("Defina RTC_SIMPLES_URL (ex.: http://rtc-simples:8082).")
        return 2
    CASES_DIR.mkdir(exist_ok=True)
    for name, (descricao, entrada) in CASES.items():
        status, saida, versions = call(base, entrada)
        case = {"descricao": descricao, "versoes": versions, "entrada": entrada,
                "status_http": status, "saida_esperada": saida}  # fmt: skip
        path = CASES_DIR / f"{name}.json"
        path.write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n")
        estados = [o.get("estadoItem") for o in (saida.get("objetos") or [])]
        print(f"{name}: HTTP {status} {estados or saida.get('title', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
