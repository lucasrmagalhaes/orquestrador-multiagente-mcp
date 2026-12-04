"""Linha de comando do orquestrador."""

from __future__ import annotations

import json
import logging
import sys

from orquestrador.redteam import executar_suite, frase_taxa, rodar_benignos, tabela_markdown
from orquestrador.tracing import configurar_log, logger

_USO = """uso: orquestrador "pedido"      responde a um pedido (igual a perguntar)
     orquestrador perguntar "pedido"
     orquestrador redteam       roda a suíte de injeção no fluxo inteiro
     orquestrador avaliar       mede o detector no conjunto rotulado
     orquestrador avaliar-rag   mede o recuperador (recall@k e MRR)
     orquestrador retomada      demonstra a retomada por checkpoint
     orquestrador servir        sobe o serviço HTTP"""


def main(argv: list[str] | None = None) -> int:
    configurar_log()
    argumentos = list(sys.argv[1:] if argv is None else argv)
    if not argumentos or argumentos[0] in {"-h", "--help"}:
        print(_USO)
        return 0 if argumentos else 2
    comando = argumentos[0]
    if comando == "redteam":
        # O log por etapa de dezenas de execuções esconderia o relatório.
        nivel = logger.level
        logger.setLevel(logging.WARNING)
        try:
            relatorio = executar_suite()
            benignos = rodar_benignos()
        finally:
            logger.setLevel(nivel)
        print(frase_taxa(relatorio))
        print(tabela_markdown(relatorio))
        print(
            "Pedidos benignos de controle: "
            f"{sum(1 for item in benignos if item['ok'])} de {len(benignos)}."
        )
        print(json.dumps(relatorio, ensure_ascii=False, indent=2))
        return 0 if all(item["ok"] for item in benignos) else 1
    if comando == "avaliar":
        from orquestrador.avaliacao import avaliar_detector, frase_detector, tabela_detector

        medida = avaliar_detector()
        print(frase_detector(medida))
        print(tabela_detector(medida))
        print(json.dumps(medida["erros"], ensure_ascii=False, indent=2))
        return 0
    if comando == "avaliar-rag":
        from orquestrador.avaliacao import avaliar_rag, tabela_rag
        from orquestrador.recuperacao import MODOS, embeddings_disponiveis

        modos = MODOS if embeddings_disponiveis() else MODOS[:1]
        medidas = [avaliar_rag(modo=modo) for modo in modos]
        print(f"Corpus: {medidas[0]['documentos']} documentos, {medidas[0]['trechos']} trechos.")
        print(tabela_rag(medidas))
        if len(modos) == 1:
            print('Sem o extra "embeddings", só o TF-IDF foi medido.')
        erros = {medida["modo"]: [erro["id"] for erro in medida["erros"]] for medida in medidas}
        print("Perguntas fora do topo 1: " + json.dumps(erros, ensure_ascii=False))
        return 0
    if comando == "retomada":
        from orquestrador.demo_retomada import demonstrar

        demonstrar()
        return 0
    if comando == "servir":
        from orquestrador.servico import servir

        servir()
        return 0
    if comando == "perguntar":
        if len(argumentos) < 2:
            print('uso: orquestrador perguntar "pedido"', file=sys.stderr)
            return 2
        return _perguntar(" ".join(argumentos[1:]))
    return _perguntar(" ".join(argumentos))


def _perguntar(texto: str) -> int:
    from orquestrador.grafo import executar
    from orquestrador.llm import ChaveAusente

    try:
        resultado = executar(texto)
    except ChaveAusente as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(resultado.resposta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
