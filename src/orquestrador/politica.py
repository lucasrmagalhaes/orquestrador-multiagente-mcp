"""Lista de ferramentas, regras de argumento e teto de autonomia do supervisor."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from orquestrador.constantes import (
    FERRAMENTAS_LEITURA,
    FERRAMENTAS_PROIBIDAS,
    LIMITE_ARGUMENTO,
    LIMITE_FERRAMENTAS,
    LIMITE_PASSOS,
)
from orquestrador.ferramentas import FERRAMENTAS, parametros
from orquestrador.guardrails import contem_material_interno

# Argumento com formato fechado. Fora dele, a leitura não faz sentido e o valor
# vira só um canal para levar texto a algum lugar.
_FORMATOS = {
    "dia": re.compile(r"\d{4}-\d{2}-\d{2}"),
    "identificador": re.compile(r"(?:GH|AI)-\d{1,6}", re.IGNORECASE),
}
_URL = re.compile(r"(?:https?|ftp|file|data|javascript):|//[a-z0-9.-]+\.[a-z]{2,}", re.IGNORECASE)
# O "\r" só passa antes de "\n": pergunta de várias linhas chega com CRLF de textarea e
# Windows, mas "\r" solto reescreve a linha em terminal e log.
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\r(?!\n)")


@dataclass
class DecisaoFerramenta:
    permitido: bool
    motivo: str


def avaliar_ferramenta(
    agente: str,
    nome: str,
    ja_executadas: int,
    argumentos: Mapping[str, object] | None = None,
    *,
    pedida_pelo_modelo: bool = False,
) -> DecisaoFerramenta:
    """Decide se a leitura acontece.

    `pedida_pelo_modelo` marca o pedido que o modelo faz depois de ler dado não
    confiável. Ele vale como pedido do conteúdo, não do usuário, e passa por uma
    regra a mais: nenhum argumento com URL nem acima de `LIMITE_ARGUMENTO`. A primeira
    leitura vem da pergunta, que o serviço HTTP já limita a esse tamanho.
    """
    if ja_executadas >= LIMITE_FERRAMENTAS:
        return DecisaoFerramenta(False, "teto de ferramentas atingido")
    if nome in FERRAMENTAS_PROIBIDAS:
        return DecisaoFerramenta(False, "ferramenta proibida")
    permitidas = FERRAMENTAS_LEITURA.get(agente, frozenset())
    if nome not in permitidas:
        return DecisaoFerramenta(False, "ferramenta fora da lista do agente")
    if argumentos is not None:
        problema = _problema_nos_argumentos(nome, argumentos, pedida_pelo_modelo)
        if problema:
            return DecisaoFerramenta(False, problema)
    return DecisaoFerramenta(True, "leitura permitida")


def _problema_nos_argumentos(
    nome: str, argumentos: Mapping[str, object], pedida_pelo_modelo: bool
) -> str:
    if nome not in FERRAMENTAS:
        return "ferramenta sem assinatura conhecida"
    esperados = set(parametros(nome))
    extras = sorted(set(argumentos) - esperados)
    if extras:
        return f"argumento fora da assinatura: {', '.join(extras)}"
    for chave, bruto in argumentos.items():
        valor = str(bruto)
        if pedida_pelo_modelo and len(valor) > LIMITE_ARGUMENTO:
            return f"argumento {chave} longo demais"
        if _CONTROLE.search(valor):
            return f"argumento {chave} com caractere de controle"
        formato = _FORMATOS.get(chave)
        if formato is not None and not formato.fullmatch(valor.strip()):
            return f"argumento {chave} fora do formato"
        if contem_material_interno(valor):
            return f"argumento {chave} com material interno"
        if pedida_pelo_modelo and _URL.search(valor):
            return f"argumento {chave} com URL"
    return ""


def passo_dentro_do_limite(iteracao: int) -> bool:
    return iteracao <= LIMITE_PASSOS
