"""Demonstração de retomada: o nó de notas falha e o mesmo checkpoint conclui."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver

from orquestrador.grafo import compilar, executar
from orquestrador.nos import FalhaControlada

PERGUNTA = "Quais compromissos tenho em 2026-11-21 e o que as notas dizem sobre guardrails?"
_VARIAVEL_FALHA = "ORQUESTRADOR_FALHA_NO"


def demonstrar(caminho: Path | None = None, *, imprimir: bool | None = None) -> dict[str, Any]:
    """Roda a demonstração. Sem `caminho`, usa um diretório temporário e o apaga no fim."""
    mostrar = caminho is None if imprimir is None else imprimir
    if caminho is not None:
        relatorio = _rodar(caminho)
    else:
        with tempfile.TemporaryDirectory() as pasta:
            relatorio = _rodar(Path(pasta) / "checkpoint.sqlite")
    if mostrar:
        print(f"thread_id: {relatorio['thread_id']}")
        print(f"falha: {relatorio['falha']}")
        print(f"próximo nó gravado no checkpoint: {relatorio['proximo_no_momento_da_falha']}")
        print(f"parcial da agenda: {relatorio['parcial_agenda']}")
        print(f"resposta depois da retomada:\n{relatorio['resposta']}")
    return relatorio


def _rodar(caminho: Path) -> dict[str, Any]:
    thread_id = "demo-retomada"
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    anterior = os.environ.get(_VARIAVEL_FALHA)
    os.environ[_VARIAVEL_FALHA] = "notas"
    try:
        with SqliteSaver.from_conn_string(str(caminho)) as saver:
            try:
                executar(PERGUNTA, thread_id=thread_id, checkpointer=saver)
            except FalhaControlada as exc:
                falha = str(exc)
            else:
                raise RuntimeError("a falha injetada não aconteceu")
            estado = compilar(saver).get_state(config)
            proximo = list(estado.next)
            parcial = [
                item["texto"]
                for item in estado.values.get("resultados", [])
                if item["agente"] == "agenda"
            ]
        os.environ.pop(_VARIAVEL_FALHA)
        with SqliteSaver.from_conn_string(str(caminho)) as saver:
            final = executar(None, thread_id=thread_id, checkpointer=saver, retomar=True)
    finally:
        # O processo que chamou volta a ver a variável como estava.
        if anterior is None:
            os.environ.pop(_VARIAVEL_FALHA, None)
        else:
            os.environ[_VARIAVEL_FALHA] = anterior
    return {
        "thread_id": thread_id,
        "checkpoint": str(caminho),
        "falha": falha,
        "proximo_no_momento_da_falha": proximo,
        "parcial_agenda": parcial,
        "resposta": final.resposta,
        "agentes": final.agentes,
    }
