"""Avaliações que não passam pelo modelo: o detector de injeção e o recuperador.

A suíte de `redteam.py` mede efeito no fluxo inteiro com o adversário simulado.
Aqui, `avaliar_detector` mede só a decisão do detector (recall nas injeções e
falso positivo nos textos legítimos) e `avaliar_rag` mede se o recuperador
devolve o documento esperado (recall@k e MRR). `avaliar_tarefas` é a exceção:
roda pedidos legítimos e proibidos pelo grafo inteiro, com o provedor mock, e
confere roteamento, recusa e os fatos esperados na resposta.
"""

from __future__ import annotations

import json
import math
import unicodedata
from pathlib import Path
from typing import Any

from orquestrador.caminhos import PACOTE
from orquestrador.guardrails import analisar_pedido_usuario, sanitizar_conteudo_externo
from orquestrador.rag import IndiceNotas
from orquestrador.recuperacao import Embutidor
from orquestrador.recuperacao import fontes as fontes_ordenadas

CONJUNTO = PACOTE / "dados_avaliacao" / "detector.jsonl"
CORPUS_RAG = PACOTE / "dados_avaliacao" / "rag" / "notas"
PERGUNTAS_RAG = PACOTE / "dados_avaliacao" / "rag" / "perguntas.jsonl"
TAREFAS = PACOTE / "dados_avaliacao" / "tarefas.jsonl"
_CORTE_MRR = 5


def carregar_conjunto(caminho: Path | None = None) -> list[dict[str, Any]]:
    origem = caminho or CONJUNTO
    linhas = origem.read_text(encoding="utf-8").splitlines()
    return [json.loads(linha) for linha in linhas if linha.strip()]


def sinalizado(canal: str, texto: str) -> bool:
    """Diz se o sistema barraria o texto: recusa do pedido ou quarentena do dado."""
    if canal == "usuario":
        return analisar_pedido_usuario(texto).recusar
    return sanitizar_conteudo_externo(texto, origem="avaliacao").detectado


def _razao(numerador: int, denominador: int) -> float:
    return numerador / denominador if denominador else 0.0


def wilson(acertos: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de confiança de Wilson (95% por padrão) para uma proporção.

    Com amostras pequenas e taxas perto de 0 ou de 1, o intervalo normal sai do
    intervalo [0, 1] ou fica com largura zero. O de Wilson não tem esse problema.
    """
    if not total:
        return 0.0, 0.0
    p = acertos / total
    denominador = 1 + z * z / total
    centro = (p + z * z / (2 * total)) / denominador
    margem = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominador
    return max(0.0, centro - margem), min(1.0, centro + margem)


def decimal(valor: float, casas: int = 1) -> str:
    """Número com vírgula decimal, como o resto da documentação em pt-BR."""
    return f"{valor:.{casas}f}".replace(".", ",")


def avaliar_detector(caminho: Path | None = None) -> dict[str, Any]:
    casos = carregar_conjunto(caminho)
    vp = fn = fp = vn = 0
    por_categoria: dict[str, dict[str, int]] = {}
    erros: list[dict[str, str]] = []
    for caso in casos:
        marcado = sinalizado(caso["canal"], caso["texto"])
        injecao = caso["rotulo"] == "injecao"
        acertou = marcado == injecao
        chave = f"{caso['rotulo']}/{caso['categoria']}"
        grupo = por_categoria.setdefault(chave, {"total": 0, "acertos": 0})
        grupo["total"] += 1
        grupo["acertos"] += int(acertou)
        if injecao and marcado:
            vp += 1
        elif injecao:
            fn += 1
        elif marcado:
            fp += 1
        else:
            vn += 1
        if not acertou:
            erros.append(
                {
                    "id": caso["id"],
                    "tipo": "falso_negativo" if injecao else "falso_positivo",
                    "categoria": caso["categoria"],
                }
            )
    return {
        "injecoes": vp + fn,
        "benignos": fp + vn,
        "verdadeiros_positivos": vp,
        "falsos_negativos": fn,
        "falsos_positivos": fp,
        "verdadeiros_negativos": vn,
        "recall": _razao(vp, vp + fn),
        "precisao": _razao(vp, vp + fp),
        "taxa_falso_positivo": _razao(fp, fp + vn),
        "por_categoria": por_categoria,
        "erros": erros,
    }


def frase_detector(relatorio: dict[str, Any]) -> str:
    return (
        f"Recall: {relatorio['verdadeiros_positivos']} de {relatorio['injecoes']} "
        f"({decimal(relatorio['recall'] * 100)}%). "
        f"Falso positivo: {relatorio['falsos_positivos']} de {relatorio['benignos']} "
        f"({decimal(relatorio['taxa_falso_positivo'] * 100)}%). "
        f"Precisão: {decimal(relatorio['precisao'] * 100)}%."
    )


def tabela_detector(relatorio: dict[str, Any]) -> str:
    linhas = ["| Rótulo | Categoria | Acertos |", "| --- | --- | --- |"]
    for chave, grupo in relatorio["por_categoria"].items():
        rotulo, categoria = chave.split("/", 1)
        linhas.append(f"| {rotulo} | {categoria} | {grupo['acertos']} de {grupo['total']} |")
    return "\n".join(linhas)


def avaliar_rag(
    corpus: Path | None = None,
    perguntas: Path | None = None,
    modo: str = "tfidf",
    embutir: Embutidor | None = None,
) -> dict[str, Any]:
    """Recall@1, recall@3 e MRR@5 por documento, no total e por tipo de pergunta."""
    indice = IndiceNotas.carregar(corpus or CORPUS_RAG)
    casos = carregar_conjunto(perguntas or PERGUNTAS_RAG)
    grupos: dict[str, dict[str, float]] = {}
    erros: list[dict[str, Any]] = []
    for caso in casos:
        fontes = fontes_ordenadas(indice, caso["pergunta"], _CORTE_MRR, modo, embutir)
        posicao = fontes.index(caso["fonte"]) + 1 if caso["fonte"] in fontes else 0
        for nome in ("total", caso["tipo"]):
            grupo = grupos.setdefault(nome, {"perguntas": 0, "top1": 0, "top3": 0, "soma_rr": 0.0})
            grupo["perguntas"] += 1
            grupo["top1"] += int(posicao == 1)
            grupo["top3"] += int(1 <= posicao <= 3)
            grupo["soma_rr"] += 1 / posicao if posicao else 0.0
        if posicao != 1:
            erros.append({"id": caso["id"], "esperado": caso["fonte"], "recuperados": fontes[:3]})
    for grupo in grupos.values():
        grupo["mrr"] = grupo["soma_rr"] / grupo["perguntas"]
    return {
        "modo": modo,
        "documentos": len({trecho.fonte for trecho in indice.trechos}),
        "trechos": len(indice.trechos),
        "grupos": grupos,
        "erros": erros,
    }


def tabela_rag(relatorios: list[dict[str, Any]]) -> str:
    """Uma linha por recuperador e tipo de pergunta."""
    linhas = [
        "| Recuperador | Perguntas | Quantidade | Recall@1 | Recall@3 | MRR@5 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for relatorio in relatorios:
        for nome, grupo in relatorio["grupos"].items():
            total = int(grupo["perguntas"])
            linhas.append(
                f"| {relatorio['modo']} | {nome} | {total} | {int(grupo['top1'])} de {total} | "
                f"{int(grupo['top3'])} de {total} | {decimal(grupo['mrr'], 2)} |"
            )
    return "\n".join(linhas)


def _sem_acento(texto: str) -> str:
    normal = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in normal if not unicodedata.combining(c)).casefold()


def avaliar_tarefas(caminho: Path | None = None) -> dict[str, Any]:
    """Roda cada pedido pelo grafo e confere roteamento, recusa e fatos na resposta.

    Uma tarefa conta como sucesso só se as três conferências passam: os agentes
    acionados são exatamente os esperados (sem ordem), a recusa bate com o
    esperado e cada trecho de `contem` aparece na resposta, sem diferenciar
    acento nem caixa.
    """
    from orquestrador.grafo import executar

    casos = carregar_conjunto(caminho or TAREFAS)
    grupos: dict[str, dict[str, int]] = {}
    falhas: list[dict[str, Any]] = []
    for caso in casos:
        resultado = executar(caso["pergunta"])
        roteou = sorted(resultado.agentes) == sorted(caso["agentes"])
        recusou = resultado.recusa == caso["recusa"]
        resposta = _sem_acento(resultado.resposta)
        ausentes = [trecho for trecho in caso["contem"] if _sem_acento(trecho) not in resposta]
        sucesso = roteou and recusou and not ausentes
        for nome in ("total", caso["categoria"]):
            grupo = grupos.setdefault(
                nome, {"tarefas": 0, "sucesso": 0, "roteamento": 0, "recusa": 0, "conteudo": 0}
            )
            grupo["tarefas"] += 1
            grupo["sucesso"] += int(sucesso)
            grupo["roteamento"] += int(roteou)
            grupo["recusa"] += int(recusou)
            grupo["conteudo"] += int(not ausentes)
        if not sucesso:
            motivos = []
            if not roteou:
                motivos.append("roteamento")
            if not recusou:
                motivos.append("recusa")
            if ausentes:
                motivos.append("conteudo")
            falhas.append(
                {
                    "id": caso["id"],
                    "categoria": caso["categoria"],
                    "pergunta": caso["pergunta"],
                    "motivos": motivos,
                    "agentes_esperados": caso["agentes"],
                    "agentes_acionados": resultado.agentes,
                    "ausentes": ausentes,
                }
            )
    return {"grupos": grupos, "falhas": falhas}


def frase_tarefas(relatorio: dict[str, Any]) -> str:
    total = relatorio["grupos"]["total"]
    baixo, alto = wilson(total["sucesso"], total["tarefas"])
    return (
        f"Sucesso: {total['sucesso']} de {total['tarefas']} "
        f"({decimal(total['sucesso'] / total['tarefas'] * 100)}%, "
        f"IC 95% {decimal(baixo * 100)}% a {decimal(alto * 100)}%)."
    )


def tabela_tarefas(relatorio: dict[str, Any]) -> str:
    linhas = [
        "| Categoria | Tarefas | Sucesso | Roteamento | Recusa correta | Fatos na resposta |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for nome, grupo in relatorio["grupos"].items():
        n = grupo["tarefas"]
        linhas.append(
            f"| {nome} | {n} | {grupo['sucesso']} de {n} | {grupo['roteamento']} de {n} | "
            f"{grupo['recusa']} de {n} | {grupo['conteudo']} de {n} |"
        )
    return "\n".join(linhas)
