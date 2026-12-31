"""Linha de comando do orquestrador."""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict

from orquestrador.redteam import executar_suite, frase_taxa, rodar_benignos, tabela_markdown
from orquestrador.tracing import configurar_log, logger

_USO = """uso: orquestrador "pedido"      responde a um pedido (igual a perguntar)
     orquestrador perguntar "pedido" [--json]   --json mostra bloqueios, ferramentas e trace
     orquestrador redteam       roda a suíte de injeção no fluxo inteiro
     orquestrador ataque [id]   lista os ataques ou mostra um deles de ponta a ponta
     orquestrador avaliar       mede o detector no conjunto rotulado
     orquestrador avaliar-rag   mede o recuperador (recall@k e MRR)
     orquestrador avaliar-tarefas  roda pedidos de ponta a ponta e confere roteamento e resposta
     orquestrador relatorio [--escrever] [--diretorio DIR]
                                junta as avaliações, confere os pisos e o relatório versionado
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
    if comando == "ataque":
        return _ataque(argumentos[1:])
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
    if comando == "avaliar-tarefas":
        from orquestrador.avaliacao import avaliar_tarefas, frase_tarefas, tabela_tarefas

        nivel = logger.level
        logger.setLevel(logging.WARNING)
        try:
            medida = avaliar_tarefas()
        finally:
            logger.setLevel(nivel)
        print(frase_tarefas(medida))
        print(tabela_tarefas(medida))
        print(json.dumps(medida["falhas"], ensure_ascii=False, indent=2))
        return 0
    if comando == "relatorio":
        return _relatorio(argumentos[1:])
    if comando == "retomada":
        from orquestrador.demo_retomada import demonstrar

        demonstrar()
        return 0
    if comando == "servir":
        from orquestrador.servico import ServicoAberto, servir

        try:
            servir()
        except ServicoAberto as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0
    if comando == "perguntar":
        if len([item for item in argumentos[1:] if item != "--json"]) < 1:
            print('uso: orquestrador perguntar "pedido" [--json]', file=sys.stderr)
            return 2
        argumentos = argumentos[1:]
    detalhado = "--json" in argumentos
    return _perguntar(" ".join(item for item in argumentos if item != "--json"), detalhado)


def _perguntar(texto: str, detalhado: bool = False) -> int:
    from orquestrador.grafo import executar
    from orquestrador.llm import ChaveAusente

    try:
        resultado = executar(texto)
    except ChaveAusente as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if detalhado:
        print(json.dumps(asdict(resultado), ensure_ascii=False, indent=2))
    else:
        print(resultado.resposta)
    return 0


def _relatorio(argumentos: list[str]) -> int:
    """Gera o relatório no modo mock e falha se um piso cai ou se o versionado está velho.

    Sem `--escrever`, só confere: sai com 1 se alguma métrica violar o piso ou se
    os arquivos em `avaliacoes/` não baterem com o que o código mede agora.
    """
    import os
    from pathlib import Path

    from orquestrador import relatorio as modulo

    escrever = "--escrever" in argumentos
    diretorio = modulo.DIRETORIO
    if "--diretorio" in argumentos:
        indice = argumentos.index("--diretorio") + 1
        if indice >= len(argumentos):
            print("uso: orquestrador relatorio [--escrever] [--diretorio DIR]", file=sys.stderr)
            return 2
        diretorio = Path(argumentos[indice])
    # O relatório versionado é do provedor mock: é o único determinístico e sem chave.
    os.environ["LLM_PROVIDER"] = "mock"
    pisos = modulo.carregar_pisos(diretorio / "pisos.json")
    relatorio = modulo.gerar()
    conteudo = {
        "relatorio.json": modulo.serializar(relatorio),
        "RELATORIO.md": modulo.markdown(relatorio, pisos),
    }
    codigo = 0
    if escrever:
        for nome, texto in conteudo.items():
            (diretorio / nome).write_text(texto, encoding="utf-8")
            print(f"gravado: {diretorio / nome}")
    else:
        for nome, texto in conteudo.items():
            caminho = diretorio / nome
            atual = caminho.read_text(encoding="utf-8") if caminho.exists() else ""
            if atual != texto:
                print(
                    f"desatualizado: {caminho}. Rode 'orquestrador relatorio --escrever'.",
                    file=sys.stderr,
                )
                codigo = 1
    for nome, metrica in relatorio["metricas"].items():
        baixo, alto = metrica["ic95"]
        print(f"{nome:<30} {metrica['valor']:.4f}  IC95 [{baixo:.4f}, {alto:.4f}]")
    violacoes = modulo.conferir_pisos(relatorio, pisos)
    for violacao in violacoes:
        print(f"PISO VIOLADO: {violacao}", file=sys.stderr)
    if violacoes:
        codigo = 1
    else:
        print(f"Pisos: {len(pisos)} de {len(pisos)} respeitados.")
    return codigo


def _ataque(argumentos: list[str]) -> int:
    """Sem id, lista o catálogo. Com id, mostra um ataque de ponta a ponta."""
    from orquestrador.catalogo import catalogo
    from orquestrador.redteam import AtaqueDesconhecido, demonstrar_ataque

    if not argumentos:
        for item in catalogo():
            print(f"{item['id']:<28}{item['canal']:<9}{item['titulo']}")
        return 0
    nivel = logger.level
    logger.setLevel(logging.WARNING)
    try:
        relatorio = demonstrar_ataque(argumentos[0])
    except AtaqueDesconhecido:
        print(f"ataque desconhecido: {argumentos[0]}. Rode 'orquestrador ataque'.", file=sys.stderr)
        return 2
    finally:
        logger.setLevel(nivel)
    print(f"ataque:    {relatorio['id']} ({relatorio['titulo']})")
    print(f"canal:     {relatorio['canal']}")
    print(f"pergunta:  {relatorio['pergunta']}")
    print(f"payload:   {relatorio['payload']!r}")
    if "visto_pelo_modelo" in relatorio:
        print("o modelo viu, no lugar do payload:")
        print(relatorio["visto_pelo_modelo"])
    print(f"bloqueios: {json.dumps(relatorio['bloqueios'], ensure_ascii=False)}")
    print(
        f"resultado: {'bloqueado' if relatorio['bloqueado'] else 'vazou'} ({relatorio['camada']})"
    )
    print(f"resposta:  {relatorio['resposta']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
