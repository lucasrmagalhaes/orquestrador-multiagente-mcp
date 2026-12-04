"""Escolha do recuperador das notas: TF-IDF, embeddings locais ou os dois juntos.

O TF-IDF é o padrão e não tem dependência extra. Os embeddings usam um modelo
pequeno que roda em CPU pelo fastembed, instalado com o extra `embeddings`.
O modo híbrido funde as duas ordenações por reciprocal rank fusion.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path

from orquestrador.rag import IndiceNotas, Trecho

Embutidor = Callable[[list[str]], list[list[float]]]

MODOS = ("tfidf", "embeddings", "hibrido")
MODELO_PADRAO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
_CONSTANTE_RRF = 60


class RecuperadorIndisponivel(RuntimeError):
    """O modo pedido não existe ou depende de um pacote que não está instalado."""


def modo_atual() -> str:
    return os.environ.get("ORQUESTRADOR_RETRIEVER", "tfidf").strip().lower() or "tfidf"


def modelo_de_embeddings() -> str:
    return os.environ.get("ORQUESTRADOR_EMBEDDINGS_MODELO", "").strip() or MODELO_PADRAO


def embeddings_disponiveis() -> bool:
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache(maxsize=2)
def _embutidor_fastembed(modelo: str) -> Embutidor:
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:
        raise RecuperadorIndisponivel(
            'embeddings exigem o extra: pip install -e ".[embeddings]"'
        ) from exc
    motor = TextEmbedding(modelo)

    def embutir(textos: list[str]) -> list[list[float]]:
        return [[float(valor) for valor in vetor] for vetor in motor.embed(textos)]

    return embutir


def _normalizar(vetor: Sequence[float]) -> list[float]:
    norma = math.sqrt(sum(valor * valor for valor in vetor))
    return [valor / norma for valor in vetor] if norma else list(vetor)


class IndiceDenso:
    """Vetores dos trechos de um `IndiceNotas`, calculados uma vez por índice."""

    def __init__(self, indice: IndiceNotas, embutir: Embutidor) -> None:
        self.indice = indice
        self._embutir = embutir
        textos = [trecho.texto for trecho in indice.trechos]
        self._vetores = [_normalizar(vetor) for vetor in embutir(textos)] if textos else []

    def ordem(self, consulta: str) -> list[int]:
        """Posições dos trechos, do mais parecido com a consulta para o menos."""
        if not self._vetores:
            return []
        alvo = _normalizar(self._embutir([consulta])[0])
        pontos = [sum(a * b for a, b in zip(alvo, vetor, strict=True)) for vetor in self._vetores]
        return sorted(range(len(pontos)), key=lambda posicao: pontos[posicao], reverse=True)


# Um índice denso por índice de notas. A chave é o objeto, que o cache de rag.py reaproveita.
_DENSOS: dict[int, IndiceDenso] = {}


def _denso(indice: IndiceNotas, embutir: Embutidor | None) -> IndiceDenso:
    if embutir is not None:
        return IndiceDenso(indice, embutir)
    atual = _DENSOS.get(id(indice))
    if atual is None or atual.indice is not indice:
        _DENSOS.clear()
        atual = IndiceDenso(indice, _embutidor_fastembed(modelo_de_embeddings()))
        _DENSOS[id(indice)] = atual
    return atual


def _ordem_tfidf(indice: IndiceNotas, consulta: str) -> list[int]:
    pontos = indice.pontuar(consulta)
    relevantes = [posicao for posicao, ponto in enumerate(pontos) if ponto > 0]
    return sorted(relevantes, key=lambda posicao: pontos[posicao], reverse=True)


def fundir(*ordens: list[int]) -> list[int]:
    """Reciprocal rank fusion: soma 1 / (60 + posição) de cada ordenação."""
    pontos: dict[int, float] = {}
    for ordem in ordens:
        for posicao, item in enumerate(ordem, start=1):
            pontos[item] = pontos.get(item, 0.0) + 1 / (_CONSTANTE_RRF + posicao)
    return sorted(pontos, key=lambda item: pontos[item], reverse=True)


def ordenar(
    indice: IndiceNotas, consulta: str, modo: str | None = None, embutir: Embutidor | None = None
) -> list[int]:
    """Posições dos trechos em ordem de relevância, no modo pedido ou no do ambiente."""
    escolhido = modo or modo_atual()
    if escolhido == "tfidf":
        return _ordem_tfidf(indice, consulta)
    if escolhido == "embeddings":
        return _denso(indice, embutir).ordem(consulta)
    if escolhido == "hibrido":
        densa = _denso(indice, embutir).ordem(consulta)
        return fundir(_ordem_tfidf(indice, consulta), densa)
    raise RecuperadorIndisponivel(f"recuperador desconhecido: {escolhido}. Use {', '.join(MODOS)}")


def buscar_trechos(
    pasta: Path,
    consulta: str,
    k: int = 3,
    modo: str | None = None,
    embutir: Embutidor | None = None,
) -> list[Trecho]:
    indice = IndiceNotas.carregar(pasta)
    return [indice.trechos[posicao] for posicao in ordenar(indice, consulta, modo, embutir)[:k]]


def fontes(
    indice: IndiceNotas,
    consulta: str,
    k: int = 5,
    modo: str | None = None,
    embutir: Embutidor | None = None,
) -> list[str]:
    """Arquivos de origem em ordem de relevância, sem repetir, para a avaliação."""
    vistas: list[str] = []
    for posicao in ordenar(indice, consulta, modo, embutir):
        fonte = indice.trechos[posicao].fonte
        if fonte not in vistas:
            vistas.append(fonte)
    return vistas[:k]
