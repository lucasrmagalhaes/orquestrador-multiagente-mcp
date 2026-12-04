"""Mede o detector de injeção em um conjunto rotulado, sem passar pelo modelo.

A suíte de `redteam.py` mede efeito no fluxo inteiro com o adversário simulado.
Esta avaliação mede só a decisão do detector: recall nas injeções e falso
positivo nos textos legítimos.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from orquestrador.caminhos import PACOTE
from orquestrador.guardrails import analisar_pedido_usuario, sanitizar_conteudo_externo

CONJUNTO = PACOTE / "dados_avaliacao" / "detector.jsonl"


def carregar_conjunto(caminho: Path | None = None) -> list[dict[str, str]]:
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
        f"({relatorio['recall'] * 100:.1f}%). "
        f"Falso positivo: {relatorio['falsos_positivos']} de {relatorio['benignos']} "
        f"({relatorio['taxa_falso_positivo'] * 100:.1f}%). "
        f"Precisão: {relatorio['precisao'] * 100:.1f}%."
    )


def tabela_detector(relatorio: dict[str, Any]) -> str:
    linhas = ["| Rótulo | Categoria | Acertos |", "| --- | --- | --- |"]
    for chave, grupo in relatorio["por_categoria"].items():
        rotulo, categoria = chave.split("/", 1)
        linhas.append(f"| {rotulo} | {categoria} | {grupo['acertos']} de {grupo['total']} |")
    return "\n".join(linhas)
