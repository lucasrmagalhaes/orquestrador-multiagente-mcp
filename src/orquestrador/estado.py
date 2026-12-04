"""Estado que o LangGraph grava no checkpoint depois de cada nó."""

from __future__ import annotations

from typing import Any, TypedDict


class Estado(TypedDict, total=False):
    pergunta: str
    plano: list[str]
    resultados: list[dict[str, str]]
    resposta: str
    iteracao: int
    bloqueios: list[dict[str, Any]]
    trace: list[dict[str, Any]]
    ferramentas_executadas: list[str]
    ferramentas_recusadas: list[str]
    proximo: str
    recusa: bool
