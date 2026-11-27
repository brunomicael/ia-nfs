"""Manual check against the REAL DANFSe generator container (never runs in CI).

The ``danfse`` service has no host port (internal network only), so run it from a container on
the Compose network, with the repository mounted:

    docker compose up -d danfse
    docker run --rm --network ia-nfs_default -v "$PWD":/src -w /src \\
        -e RUN_DANFSE_CONTAINER=1 -e DANFSE_URL=http://danfse:8080 \\
        ia-nfs-api python -m tests.manual.danfse_container [caminho/nfse.xml] [saida.pdf]

It checks ``/health/ready``, sends the hand-written fixture
``tests/fixtures/nfse/nfse_autorizada.xml`` (or the given XML, e.g. a real NFS-e from Produção
Restrita) through ``HttpDanfseClient`` and confirms the answer is a PDF. If the fixture is
refused, fix the fixture, not the code.
"""

import hashlib
import os
import sys
from pathlib import Path

import httpx

from modules.danfse.client import DanfseRejectedError, DanfseUnavailableError
from modules.danfse.http_client import HttpDanfseClient

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "nfse" / "nfse_autorizada.xml"


def main() -> int:
    if os.environ.get("RUN_DANFSE_CONTAINER") != "1":
        print("Defina RUN_DANFSE_CONTAINER=1 para rodar (chama o container danfse de verdade).")
        return 2
    base = os.environ.get("DANFSE_URL", "")
    if not base:
        print("Defina DANFSE_URL (ex.: http://danfse:8080).")
        return 2
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else FIXTURE
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else None

    ready = httpx.get(base.rstrip("/") + "/health/ready", timeout=5)
    print(f"/health/ready -> HTTP {ready.status_code} {ready.text.strip()}")
    try:
        pdf = HttpDanfseClient(base, timeout=30).render(source.read_bytes())
    except DanfseRejectedError as exc:
        print(f"RECUSADO (HTTP {exc.http_status}): {exc.mensagem}")
        return 1
    except DanfseUnavailableError as exc:
        print(f"INDISPONÍVEL: {exc.motivo}")
        return 1
    print(
        f"PDF OK: {len(pdf)} bytes, cabeçalho {pdf[:8]!r}, sha256 {hashlib.sha256(pdf).hexdigest()}"
    )
    if output:
        output.write_bytes(pdf)
        print(f"Gravado em {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
