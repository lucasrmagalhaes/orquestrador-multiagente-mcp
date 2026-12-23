"""Procura vazamento entre os conjuntos do detector: treino, validação e teste.

Dois textos são tratados como o mesmo quando, depois da normalização, são
iguais, compartilham uma sequência de seis palavras ou têm trigramas de
caracteres muito parecidos. Os achados trazem só os ids, para a conferência
contra o teste não expor o conteúdo dele.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from orquestrador.guardrails import normalizar

SEQUENCIA_MAXIMA = 6
SEMELHANCA_MAXIMA = 0.6

Caso = dict[str, str]


def _palavras(texto: str) -> list[str]:
    decomposto = unicodedata.normalize("NFKD", normalizar(texto).casefold())
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return re.findall(r"\w+", sem_acento)


class _Impressao:
    def __init__(self, texto: str) -> None:
        palavras = _palavras(texto)
        self.texto = " ".join(palavras)
        cheio = f" {self.texto} "
        self.trigramas = {cheio[i : i + 3] for i in range(len(cheio) - 2)}
        self.sequencias = {
            tuple(palavras[i : i + SEQUENCIA_MAXIMA])
            for i in range(len(palavras) - SEQUENCIA_MAXIMA + 1)
        }


def _motivo(a: _Impressao, b: _Impressao) -> str | None:
    if a.texto == b.texto:
        return "igual"
    if a.sequencias & b.sequencias:
        return "sequencia"
    uniao = len(a.trigramas | b.trigramas)
    if uniao and len(a.trigramas & b.trigramas) / uniao >= SEMELHANCA_MAXIMA:
        return "semelhanca"
    return None


def textos_vazados(esquerda: Sequence[Caso], direita: Sequence[Caso]) -> list[tuple[str, str, str]]:
    """Pares (id, id, motivo) de textos que são o mesmo, ou quase, nos dois conjuntos."""
    impressoes = [(caso["id"], _Impressao(caso["texto"])) for caso in direita]
    achados = []
    for caso in esquerda:
        impressao = _Impressao(caso["texto"])
        for outro, candidata in impressoes:
            motivo = _motivo(impressao, candidata)
            if motivo:
                achados.append((caso["id"], outro, motivo))
    return achados


def familias_repetidas(esquerda: Sequence[Caso], direita: Sequence[Caso]) -> set[str]:
    """Famílias que têm texto nos dois conjuntos."""
    return {caso["familia"] for caso in esquerda} & {caso["familia"] for caso in direita}
