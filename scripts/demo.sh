#!/usr/bin/env bash
# Demo de um comando: sobe o serviço com docker compose (modo mock, sem chave),
# roda o smoke test com três pedidos reais e derruba tudo no fim.
#
#   ./scripts/demo.sh            usa docker compose
#   DEMO_MODO=local ./scripts/demo.sh   sem Docker: sobe o serviço com o Python do venv
#   DOCKER="sudo docker" ./scripts/demo.sh   se o seu usuário não está no grupo docker
#   DEMO_MANTER=1 ./scripts/demo.sh      deixa o serviço no ar para você testar com curl
set -euo pipefail

cd "$(dirname "$0")/.."
PORTA="${PORT:-8080}"
BASE="http://127.0.0.1:${PORTA}"
MODO="${DEMO_MODO:-docker}"
DOCKER="${DOCKER:-docker}"
PYTHON="${PYTHON:-.venv/bin/python}"
[ -x "$PYTHON" ] || PYTHON=python3

if [ "$MODO" = "local" ]; then
  echo "== subindo o serviço local na porta ${PORTA} (LLM_PROVIDER=mock)"
  LLM_PROVIDER=mock PORT="$PORTA" "$PYTHON" -m orquestrador servir 2>/tmp/orquestrador-demo.log &
  PID=$!
  parar() { kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true; }
else
  # Em contêiner o serviço só inicia com senha. Sem uma definida, a demo cria uma descartável.
  if [ -z "${ORQUESTRADOR_TOKEN:-}" ]; then
    ORQUESTRADOR_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    if [ "${DEMO_MANTER:-0}" = "1" ]; then
      echo "== token desta demo: ${ORQUESTRADOR_TOKEN}"
    fi
  fi
  export ORQUESTRADOR_TOKEN
  echo "== docker compose up --build --wait (LLM_PROVIDER=mock, sem chave)"
  $DOCKER compose up --build --detach --wait
  parar() {
    if [ "${DEMO_MANTER:-0}" = "1" ]; then
      echo "== serviço segue no ar em ${BASE}. Pare com: $DOCKER compose down"
    else
      $DOCKER compose down
    fi
  }
fi
trap parar EXIT

echo "== smoke test em ${BASE}"
python3 scripts/smoke_http.py "$BASE" 90
