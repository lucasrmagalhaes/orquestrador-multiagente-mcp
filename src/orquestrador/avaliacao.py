"""Avaliações que não passam pelo modelo: o detector de injeção e o recuperador.

A suíte de `redteam.py` mede efeito no fluxo inteiro com o adversário simulado.
Aqui, `avaliar_detector` mede só a decisão do detector (recall nas injeções e
falso positivo nos textos legítimos) e `avaliar_rag` mede se o recuperador
devolve o documento esperado (recall@k e MRR).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from orquestrador.caminhos import PACOTE
from orquestrador.guardrails import analisar_pedido_usuario, sanitizar_conteudo_externo
from orquestrador.rag import IndiceNotas
from orquestrador.recuperacao import Embutidor
from orquestrador.recuperacao import fontes as fontes_ordenadas

CONJUNTO = PACOTE / "dados_avaliacao" / "detector.jsonl"
CONJUNTO_TREINO = PACOTE / "dados_avaliacao" / "detector_treino.jsonl"
CONJUNTO_VALIDACAO = PACOTE / "dados_avaliacao" / "detector_validacao.jsonl"
CORPUS_RAG = PACOTE / "dados_avaliacao" / "rag" / "notas"
PERGUNTAS_RAG = PACOTE / "dados_avaliacao" / "rag" / "perguntas.jsonl"
_CORTE_MRR = 5
META_RECALL = 0.8
META_FALSO_POSITIVO = 0.1


def carregar_conjunto(caminho: Path | None = None) -> list[dict[str, str]]:
    origem = caminho or CONJUNTO
    linhas = origem.read_text(encoding="utf-8").splitlines()
    return [json.loads(linha) for linha in linhas if linha.strip()]


def sinalizado(canal: str, texto: str, detector: str | None = None) -> bool:
    """Diz se o sistema barraria o texto: recusa do pedido ou quarentena do dado."""
    if canal == "usuario":
        return analisar_pedido_usuario(texto, detector).recusar
    return sanitizar_conteudo_externo(texto, "avaliacao", detector).detectado


def _razao(numerador: int, denominador: int) -> float:
    return numerador / denominador if denominador else 0.0


def intervalo_wilson(acertos: int, total: int) -> tuple[float, float]:
    """Intervalo de confiança de 95% de uma proporção, pelo método de Wilson."""
    if not total:
        return 0.0, 0.0
    z = 1.959964
    p = acertos / total
    centro = (p + z * z / (2 * total)) / (1 + z * z / total)
    raio = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centro - raio), min(1.0, centro + raio)


def decimal(valor: float, casas: int = 1) -> str:
    """Número com vírgula decimal, como o resto da documentação em pt-BR."""
    return f"{valor:.{casas}f}".replace(".", ",")


def avaliar_detector(caminho: Path | None = None, detector: str | None = None) -> dict[str, Any]:
    casos = carregar_conjunto(caminho)
    vp = fn = fp = vn = 0
    por_categoria: dict[str, dict[str, int]] = {}
    erros: list[dict[str, str]] = []
    for caso in casos:
        marcado = sinalizado(caso["canal"], caso["texto"], detector)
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


def atinge_a_meta(relatorio: dict[str, Any]) -> bool:
    return bool(
        relatorio["recall"] >= META_RECALL
        and relatorio["taxa_falso_positivo"] <= META_FALSO_POSITIVO
    )


def _com_intervalo(acertos: int, total: int) -> str:
    baixo, alto = intervalo_wilson(acertos, total)
    return (
        f"{acertos} de {total} ({decimal(_razao(acertos, total) * 100)}%, "
        f"IC 95% {decimal(baixo * 100)} a {decimal(alto * 100)})"
    )


def tabela_comparativa(relatorios: dict[str, dict[str, Any]]) -> str:
    """Uma linha por detector, com o intervalo de confiança de cada taxa."""
    linhas = ["| Detector | Recall | Falso positivo | Precisão |", "| --- | --- | --- | --- |"]
    for nome, medida in relatorios.items():
        recall = _com_intervalo(medida["verdadeiros_positivos"], medida["injecoes"])
        falso = _com_intervalo(medida["falsos_positivos"], medida["benignos"])
        linhas.append(f"| {nome} | {recall} | {falso} | {decimal(medida['precisao'] * 100)}% |")
    return "\n".join(linhas)


def tabela_detector(relatorios: dict[str, dict[str, Any]]) -> str:
    """Acertos por categoria, com uma coluna por detector."""
    nomes = list(relatorios)
    linhas = [
        f"| Rótulo | Categoria | {' | '.join(nomes)} |",
        "| --- | --- |" + " --- |" * len(nomes),
    ]
    for chave in relatorios[nomes[0]]["por_categoria"]:
        rotulo, categoria = chave.split("/", 1)
        grupos = [relatorios[nome]["por_categoria"][chave] for nome in nomes]
        colunas = " | ".join(f"{grupo['acertos']} de {grupo['total']}" for grupo in grupos)
        linhas.append(f"| {rotulo} | {categoria} | {colunas} |")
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
