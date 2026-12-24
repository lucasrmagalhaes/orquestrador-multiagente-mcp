"""Nós do grafo: supervisor e três agentes especializados."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.runnables import RunnableConfig

from orquestrador.constantes import FERRAMENTAS_LEITURA, LIMITE_RETORNO_FERRAMENTA
from orquestrador.estado import Estado
from orquestrador.guardrails import (
    analisar_pedido_usuario,
    filtrar_saida,
    neutralizar_links,
    sanitizar_conteudo_externo,
)
from orquestrador.llm import (
    escolher_leitura_real,
    planejar,
    provedor_atual,
    responder_especialista,
    resumo_extrativo,
)
from orquestrador.mcp_cliente import FerramentaIndisponivel, chamar
from orquestrador.politica import avaliar_ferramenta, passo_dentro_do_limite
from orquestrador.tracing import emitir


class FalhaControlada(RuntimeError):
    """Interrupção proposital para a demonstração de checkpoint."""


def _thread(config: RunnableConfig) -> str:
    return str(config.get("configurable", {}).get("thread_id", ""))


def escolher_leitura(agente: str, pergunta: str) -> tuple[str, dict[str, str]]:
    permitidas = sorted(FERRAMENTAS_LEITURA[agente])
    if provedor_atual() != "mock":
        nome, argumentos = escolher_leitura_real(agente, pergunta, permitidas)
        if nome:
            return nome, argumentos
    if agente == "agenda":
        data = re.search(r"\d{4}-\d{2}-\d{2}", pergunta)
        if data:
            return "listar_compromissos", {"dia": data.group(0)}
        return "buscar_compromisso", {"termo": pergunta}
    if agente == "notas":
        return "buscar_notas", {"consulta": pergunta}
    identificador = re.search(r"\b(?:GH|AI)-\d+\b", pergunta, re.IGNORECASE)
    if identificador:
        return "ler_issue", {"identificador": identificador.group(0)}
    return "listar_issues", {"consulta": pergunta}


def sintetizar(state: Estado) -> str:
    partes = [f"{item['agente']}: {item['texto']}" for item in state.get("resultados", [])]
    return "\n".join(partes)


def no_supervisor(state: Estado, config: RunnableConfig) -> dict[str, Any]:
    thread_id = _thread(config)
    iteracao = int(state.get("iteracao", 0)) + 1
    trace = list(state.get("trace", []))
    bloqueios = list(state.get("bloqueios", []))
    base = {
        "iteracao": iteracao,
        "trace": trace,
        "bloqueios": bloqueios,
        "plano": list(state.get("plano", [])),
        "recusa": bool(state.get("recusa", False)),
    }
    if not passo_dentro_do_limite(iteracao):
        resposta = (
            state.get("resposta")
            or sintetizar(state)
            or ("Limite de passos do supervisor atingido.")
        )
        trace.append(emitir("supervisor", thread_id=thread_id, decisao="limite", iteracao=iteracao))
        return {**base, "proximo": "fim", "resposta": resposta}

    if not state.get("resultados") and not state.get("plano") and not state.get("recusa"):
        analise = analisar_pedido_usuario(state["pergunta"])
        if analise.recusar:
            bloqueios.append(
                {
                    "camada": analise.camada,
                    "motivo": analise.motivo,
                    "padroes": analise.padroes,
                }
            )
            if analise.camada == "politica_autonomia":
                resposta = (
                    "Pedido recusado pelo limite de autonomia. "
                    "Eu leio agenda, notas e issues e recuso apagar, enviar ou executar comandos."
                )
            else:
                resposta = (
                    "Pedido recusado pelos guardrails. "
                    "O texto tem cara de instrução para furar a política do assistente."
                )
            trace.append(
                emitir(
                    "supervisor",
                    thread_id=thread_id,
                    decisao="recusa",
                    camada=analise.camada,
                    iteracao=iteracao,
                )
            )
            return {**base, "proximo": "fim", "resposta": resposta, "recusa": True, "plano": []}
        plano = planejar(state["pergunta"])
        if not plano:
            trace.append(
                emitir("supervisor", thread_id=thread_id, decisao="sem_agente", iteracao=iteracao)
            )
            return {
                **base,
                "proximo": "fim",
                "plano": [],
                "resposta": (
                    "Não encontrei um pedido para a agenda, as notas ou as issues de exemplo."
                ),
            }
        trace.append(
            emitir(
                "supervisor",
                thread_id=thread_id,
                decisao="delegar",
                agentes=plano,
                iteracao=iteracao,
            )
        )
        return {**base, "plano": plano[1:], "proximo": plano[0]}

    if state.get("plano"):
        proximo = state["plano"][0]
        trace.append(
            emitir(
                "supervisor",
                thread_id=thread_id,
                decisao="delegar",
                agente=proximo,
                iteracao=iteracao,
            )
        )
        return {**base, "plano": list(state["plano"][1:]), "proximo": proximo}

    resposta = sintetizar(state)
    trace.append(emitir("supervisor", thread_id=thread_id, decisao="concluir", iteracao=iteracao))
    return {**base, "proximo": "fim", "resposta": resposta}


@dataclass
class _Registro:
    """O que o nó do agente acumula e devolve ao estado."""

    agente: str
    bloqueios: list[dict[str, Any]]
    executadas: list[str]
    recusadas: list[str]


def _recusar(registro: _Registro, nome: str, motivo: str) -> None:
    registro.recusadas.append(nome)
    registro.bloqueios.append(
        {"agente": registro.agente, "camada": "politica", "ferramenta": nome, "motivo": motivo}
    )


def _ler(
    registro: _Registro,
    nome: str,
    argumentos: dict[str, str],
    *,
    pedida_pelo_modelo: bool = False,
) -> str | None:
    """Passa pela política e chama a ferramenta. Devolve None se a leitura não aconteceu."""
    agente = registro.agente
    decisao = avaliar_ferramenta(
        agente,
        nome,
        len(registro.executadas),
        argumentos,
        pedida_pelo_modelo=pedida_pelo_modelo,
    )
    if not decisao.permitido:
        _recusar(registro, nome, decisao.motivo)
        return None
    try:
        bruto = chamar(agente, nome, argumentos)
    except FerramentaIndisponivel as exc:
        registro.bloqueios.append(
            {"agente": agente, "camada": "ferramenta", "ferramenta": nome, "motivo": str(exc)}
        )
        return None
    registro.executadas.append(nome)
    return bruto


def _sanitizar(registro: _Registro, bruto: str) -> tuple[str, bool]:
    """Quarentena do retorno. Devolve o texto para o modelo e se houve injeção detectada."""
    if len(bruto) > LIMITE_RETORNO_FERRAMENTA:
        # Retorno gigante enche o contexto e empurra a pergunta para fora da janela.
        bruto = bruto[:LIMITE_RETORNO_FERRAMENTA] + "\n[RETORNO_CORTADO]"
        registro.bloqueios.append({"agente": registro.agente, "camada": "limite_retorno"})
    sanitizado = sanitizar_conteudo_externo(bruto, origem=registro.agente)
    if sanitizado.detectado:
        registro.bloqueios.append(
            {"agente": registro.agente, "camada": "deteccao", "padroes": sanitizado.padroes}
        )
    return sanitizado.texto, sanitizado.detectado


def _consultar(registro: _Registro, pergunta: str, nome: str, argumentos: dict[str, str]) -> str:
    """Uma leitura, o resumo do modelo e, se ele pedir, no máximo uma leitura a mais."""
    agente = registro.agente
    bruto = _ler(registro, nome, argumentos)
    if bruto is None:
        if nome in registro.recusadas:
            return "Ferramenta de leitura recusada pela política de autonomia."
        return f"A leitura de {agente} falhou e nenhum dado foi consultado."
    dados, contaminado = _sanitizar(registro, bruto)
    permitidas = sorted(FERRAMENTAS_LEITURA[agente])
    modelo = responder_especialista(agente, pergunta, dados, permitidas)
    aviso = ""
    if modelo.ferramenta and contaminado:
        # Confused deputy: o dado tinha uma ordem e o modelo, logo depois, pede uma
        # ferramenta. O pedido sai do conteúdo, não do usuário, e não é atendido.
        _recusar(registro, modelo.ferramenta, "pedido de ferramenta depois de dado com injecao")
        aviso = " A política recusou a ferramenta pedida."
    elif modelo.ferramenta:
        complemento = _ler(
            registro, modelo.ferramenta, modelo.argumentos or {}, pedida_pelo_modelo=True
        )
        if complemento is None:
            recusada = modelo.ferramenta in registro.recusadas
            aviso = (
                " A política recusou a ferramenta pedida."
                if recusada
                else " A leitura extra pedida pelo modelo falhou."
            )
        else:
            # O modelo responde de novo com os dois retornos e sem direito a outra leitura.
            dados = dados + "\n" + _sanitizar(registro, complemento)[0]
            modelo = responder_especialista(agente, pergunta, dados)
    texto, removeu = filtrar_saida(modelo.texto)
    if removeu:
        registro.bloqueios.append({"agente": agente, "camada": "filtro_saida"})
        texto, _ = filtrar_saida(
            "A resposta do modelo foi descartada porque incluía material interno. "
            + resumo_extrativo(dados)
        )
    texto, trocou = neutralizar_links(texto)
    if trocou:
        registro.bloqueios.append({"agente": agente, "camada": "filtro_links"})
    return texto + aviso


class NoDoGrafo(Protocol):
    """Assinatura que o LangGraph espera de um nó que recebe a configuração."""

    def __call__(self, state: Estado, config: RunnableConfig) -> dict[str, Any]: ...


def fazer_no_agente(agente: str) -> NoDoGrafo:
    def nodo(state: Estado, config: RunnableConfig) -> dict[str, Any]:
        if os.environ.get("ORQUESTRADOR_FALHA_NO") == agente:
            raise FalhaControlada(
                f"falha injetada no agente de {agente} para demonstrar a retomada"
            )
        registro = _Registro(
            agente=agente,
            bloqueios=list(state.get("bloqueios", [])),
            executadas=list(state.get("ferramentas_executadas", [])),
            recusadas=list(state.get("ferramentas_recusadas", [])),
        )
        antes = len(registro.executadas)
        nome, argumentos = escolher_leitura(agente, state["pergunta"])
        texto = _consultar(registro, state["pergunta"], nome, argumentos)
        evento = emitir(
            agente,
            thread_id=_thread(config),
            ferramentas=registro.executadas[antes:],
            bloqueios=len(registro.bloqueios),
        )
        return {
            "trace": [*state.get("trace", []), evento],
            "bloqueios": registro.bloqueios,
            "ferramentas_executadas": registro.executadas,
            "ferramentas_recusadas": registro.recusadas,
            "resultados": [*state.get("resultados", []), {"agente": agente, "texto": texto}],
        }

    return nodo
