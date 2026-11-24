"""Manual emission test against the REAL Produção Restrita (never runs in CI).

    RUN_NFSE_RESTRICTED=1 \\
    NFSE_BASE_URL=https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional \\
    MANUAL_PFX=/path/cert.pfx MANUAL_PFX_PASSWORD=... \\
    MANUAL_MUNICIPIO_IBGE=3106200 MANUAL_REGIME=simples_nacional \\
    MANUAL_COD_SERVICO=07.02.01 MANUAL_ALIQUOTA=2.5 [MANUAL_IM=...] [MANUAL_NUMERO=1] \\
    uv run python -m tests.manual.emit_restrita

It builds a DPS for the CNPJ of the certificate (no database involved), validates it against the
official XSDs, signs it and sends it with mTLS. It prints the outcome: authorization key, or the
API's error codes, plus the raw status and body so the JSON format and the fiscal assumptions of
``modules/nfse/fiscal_mapping.py`` can be confirmed. A production host is refused up front.
"""

import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from core.config import Settings
from modules.nfse.certificates import load_pfx
from modules.nfse.dps_builder import build_dps, dps_id
from modules.nfse.dps_input import DpsInput
from modules.nfse.http_client import HttpNfseClient
from modules.nfse.numbering import DpsNumber
from modules.nfse.response_handler import Authorized, NotAuthorized, Rejected, Unavailable
from modules.nfse.signer import sha256_hex, sign_dps
from modules.nfse.xsd_validator import validate_dps


def main() -> int:
    if os.environ.get("RUN_NFSE_RESTRICTED") != "1":
        print("Defina RUN_NFSE_RESTRICTED=1 para rodar (chama a Produção Restrita de verdade).")
        return 2
    pfx = Path(os.environ.get("MANUAL_PFX", ""))
    password = os.environ.get("MANUAL_PFX_PASSWORD", "")
    if not pfx.is_file() or not password:
        print("Defina MANUAL_PFX (caminho do .pfx) e MANUAL_PFX_PASSWORD.")
        return 2
    # Settings applies the production-host guard (NFSE_BASE_URL must be Produção Restrita).
    settings = Settings(database_url="postgresql+psycopg://x:x@localhost/x")
    if not settings.nfse_base_url:
        print("Defina NFSE_BASE_URL com a URL da Produção Restrita.")
        return 2

    certificate = load_pfx(
        pfx.parent, pfx.stem, {f"NFSE_CERT_PASSWORD_{pfx.stem.upper()}": password}
    )
    if not certificate.cnpj:
        print("Não foi possível ler o CNPJ do certificado.")
        return 2
    data = DpsInput(
        cnpj=certificate.cnpj,
        razao_social=os.environ.get("MANUAL_RAZAO", "EMPRESA DE TESTE"),
        inscricao_municipal=os.environ.get("MANUAL_IM") or None,
        municipio_ibge=os.environ.get("MANUAL_MUNICIPIO_IBGE", ""),
        regime=os.environ.get("MANUAL_REGIME", "simples_nacional"),
        cod_servico_nacional=os.environ.get("MANUAL_COD_SERVICO", "07.02.01"),
        aliquota_iss=Decimal(os.environ.get("MANUAL_ALIQUOTA", "2.5")),
        descricao="Emissão de teste em Produção Restrita",
        valor=Decimal("1.00"),
        client_found=True,
        profile_found=True,
    )
    number = DpsNumber("1", int(os.environ.get("MANUAL_NUMERO", "1")))
    xml = build_dps(data, number=number, now=datetime.now(UTC))
    issues = validate_dps(xml)
    print(
        f"DPS {dps_id(data.municipio_ibge, data.cnpj, number)} — erros de XSD: {issues or 'nenhum'}"
    )
    if issues:
        return 1
    signed = sign_dps(xml, certificate, approved_sha256=sha256_hex(xml))

    client = HttpNfseClient(settings.nfse_base_url, certificate)
    dps = dps_id(data.municipio_ibge, data.cnpj, number)
    print("já existe NFS-e para esta DPS?", client.dps_exists(dps))
    result = client.submit(signed)
    if isinstance(result, Authorized):
        print("AUTORIZADA — chave:", result.chave_acesso)
        print(result.nfse_xml[:500])
        return 0
    if isinstance(result, Rejected):
        print(f"REJEITADA (HTTP {result.http_status}):")
        for error in result.erros:
            print(" -", error.text())
        return 1
    if isinstance(result, NotAuthorized):
        print(f"RECUSADA (HTTP {result.http_status}): confira o credenciamento do contribuinte.")
        return 1
    assert isinstance(result, Unavailable)
    print("INDISPONÍVEL:", result.motivo)
    return 1


if __name__ == "__main__":
    sys.exit(main())
