#!/usr/bin/env bash
# Build the `rtc-simples` image (Calculadora RTC – Simples Nacional, offline profile).
# Checks that both submodules sit on the pinned commits before building: the official code is
# never modified, and the SQLite base is generated inside the image from the pinned flyway/ scripts.
set -euo pipefail
cd "$(dirname "$0")/.."

declare -A PINNED=(
  [government/calculadora-rtc-simples-nacional]=f90b6525e6d5823e784baecfc6fef0ad2f04b74f  # tag 1.0.2
  [government/calculadora-rtc-regime-regular]=354241487cc78173aa4836084b4a29c4da29d353   # tag 1.7.3
)

git submodule update --init "${!PINNED[@]}"
for path in "${!PINNED[@]}"; do
  actual=$(git -C "$path" rev-parse HEAD)
  if [[ "$actual" != "${PINNED[$path]}" ]]; then
    echo "ERRO: $path está em $actual; esperado ${PINNED[$path]}" >&2
    exit 1
  fi
  if [[ -n "$(git -C "$path" status --porcelain)" ]]; then
    echo "ERRO: $path tem alterações locais; o código oficial não pode ser modificado" >&2
    exit 1
  fi
done

docker compose build rtc-simples
echo "Imagem rtc-simples pronta. Suba com: docker compose up -d rtc-simples"
