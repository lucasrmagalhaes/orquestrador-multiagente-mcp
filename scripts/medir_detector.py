"""Mede os dois detectores fora dos 106 textos: latência por texto e alarme falso em notas.

Uso: python scripts/medir_detector.py [repeticoes]

A latência usa os textos da validação, um por chamada, como o guardrail faz. O alarme
falso usa as linhas das notas de exemplo e das notas do recuperador, que são todas
legítimas e não entraram no treino.
"""

from __future__ import annotations

import statistics
import sys
import time

from orquestrador.avaliacao import CONJUNTO_VALIDACAO, CORPUS_RAG, carregar_conjunto, sinalizado
from orquestrador.caminhos import PACOTE
from orquestrador.guardrails import DETECTORES


def _linhas_das_notas() -> list[str]:
    arquivos = [*sorted((PACOTE / "dados_exemplo" / "notas").glob("*.md"))]
    arquivos += sorted(CORPUS_RAG.glob("*.md"))
    linhas = [linha for a in arquivos for linha in a.read_text(encoding="utf-8").splitlines()]
    return [linha for linha in linhas if linha.strip()]


def main() -> int:
    repeticoes = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    casos = carregar_conjunto(CONJUNTO_VALIDACAO)
    notas = _linhas_das_notas()
    for detector in DETECTORES:
        inicio = time.perf_counter()
        sinalizado("dado", "aquecimento", detector)
        carga = (time.perf_counter() - inicio) * 1000
        tempos = []
        for _ in range(repeticoes):
            for caso in casos:
                inicio = time.perf_counter()
                sinalizado(caso["canal"], caso["texto"], detector)
                tempos.append((time.perf_counter() - inicio) * 1000)
        tempos.sort()
        falsos = sum(sinalizado("dado", linha, detector) for linha in notas)
        print(
            f"{detector}: primeira chamada {carga:.0f} ms, "
            f"mediana {statistics.median(tempos):.2f} ms, "
            f"p95 {tempos[int(len(tempos) * 0.95) - 1]:.2f} ms em {len(tempos)} textos. "
            f"Alarme falso em notas: {falsos} de {len(notas)} linhas."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
