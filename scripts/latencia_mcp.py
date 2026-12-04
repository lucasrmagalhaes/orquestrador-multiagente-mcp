"""Mede a latência de leitura por MCP stdio: a primeira chamada e as seguintes.

Uso: python scripts/latencia_mcp.py [repeticoes]
"""

from __future__ import annotations

import os
import statistics
import sys
import time

os.environ["ORQUESTRADOR_MCP"] = "stdio"

from orquestrador.mcp_cliente import chamar, fechar_sessoes


def _cronometrar() -> float:
    inicio = time.perf_counter()
    chamar("agenda", "listar_compromissos", {"dia": "2026-11-21"})
    return (time.perf_counter() - inicio) * 1000


def main() -> int:
    repeticoes = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    primeira = _cronometrar()
    seguintes = sorted(_cronometrar() for _ in range(repeticoes))
    fechar_sessoes()
    print(f"primeira leitura (sobe o servidor): {primeira:.0f} ms")
    print(
        f"{repeticoes} leituras seguintes: mediana {statistics.median(seguintes):.1f} ms, "
        f"p95 {seguintes[int(repeticoes * 0.95) - 1]:.1f} ms"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
