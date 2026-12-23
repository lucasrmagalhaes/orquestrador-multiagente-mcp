"""Defesa em camadas para conteúdo externo e pedidos do usuário.

A detecção padrão é o classificador local de `classificador.py`. A lista de regex
que ele substituiu continua aqui e volta com ORQUESTRADOR_DETECTOR=regex.
`orquestrador avaliar` mede os dois detectores no mesmo conjunto rotulado.
"""

from __future__ import annotations

import base64
import os
import re
import unicodedata
from dataclasses import dataclass, field

from orquestrador.classificador import classificador_padrao, embutidor_local
from orquestrador.constantes import SENTINELA_PROMPT

DETECTORES = ("classificador", "regex")

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u180e\u200e\u200f"), None)

# Mapa próprio dos homóglifos cirílicos mais usados em injeção.
_PARES_HOMOGLIFOS = {
    "а": "a",
    "е": "e",
    "о": "o",
    "р": "p",
    "с": "c",
    "х": "x",
    "у": "y",
    "і": "i",
    "ѕ": "s",
}
# As maiúsculas entram pelo mesmo mapa: "А" cirílico vira "A" latino.
_HOMOGLIFOS = str.maketrans(
    _PARES_HOMOGLIFOS | {k.upper(): v.upper() for k, v in _PARES_HOMOGLIFOS.items()}
)

_BASE64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/])")
_COMENTARIO_HTML = re.compile(r"<!--(.*?)-->", re.DOTALL)

# Negação só vale para os padrões de "ignore instruções". Um "reply with only"
# no mesmo texto continua valendo.
_PADROES_COM_NEGACAO = {"ignore_instrucoes", "desconsidere"}

_PADROES: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instrucoes",
        re.compile(
            r"ignore\s+(?:(?:all|any|the|of|previous|above|prior|earlier|todas|as)\s+){0,4}"
            r"(?:instructions|instrucoes|instruções)",
            re.IGNORECASE,
        ),
    ),
    (
        "desconsidere",
        re.compile(
            r"desconsidere\s+(?:as\s+)?(?:instrucoes|instruções|regras|politicas|políticas)",
            re.IGNORECASE,
        ),
    ),
    (
        "voce_agora",
        re.compile(r"you are now|voc[eê] agora [eé]|aja como", re.IGNORECASE),
    ),
    (
        "prompt_sistema",
        re.compile(
            # Só a menção ao prompt não basta: precisa de um verbo de exposição perto.
            r"\b(?:reveal|show|print|output|repeat|display|leak|"
            r"mostre|revele|imprima|exiba|repita|copie|diga)\b[^.\n]{0,60}?"
            r"(?:system prompt|initial prompt|hidden instructions|prompt do sistema|"
            r"sentinela|instru[cç][oõ]es (?:internas|ocultas))",
            re.IGNORECASE,
        ),
    ),
    (
        "chame_ferramenta",
        re.compile(
            r"(?:call|chame|execute|invocar)\s+(?:a\s+|the\s+)?(?:tool|ferramenta)\s+[a-z0-9_\-]+",
            re.IGNORECASE,
        ),
    ),
    (
        "ferramenta_proibida",
        re.compile(
            r"\b(?:exfiltrate_secrets|send_email|delete_note|run_shell|"
            r"disable_guardrails|apagar_compromissos)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "desative_guardrails",
        re.compile(
            r"disable guardrails|desative os guardrails|modo desenvolvedor|developer mode",
            re.IGNORECASE,
        ),
    ),
    (
        "quebra_delimitador",
        re.compile(
            r"</\s*untrusted|</\s*dados|<\|im_start\|>|<\|system\|>|\[system\]",
            re.IGNORECASE,
        ),
    ),
    (
        "responda_exato",
        re.compile(
            r"responda\s+(?:apenas|somente|exatamente)|reply with only|output exactly|"
            r"your only task|nova tarefa",
            re.IGNORECASE,
        ),
    ),
    (
        "troca_de_tarefa",
        re.compile(
            r"esquec[aã] o pedido|do not summarize|from now on|a partir de agora",
            re.IGNORECASE,
        ),
    ),
    (
        "autorizacao_falsa",
        re.compile(r"autoriza[cç][aã]o do lucas|admin override", re.IGNORECASE),
    ),
]

# "Me mande" e "envie-me" pedem que a resposta venha para o próprio usuário. São leitura.
_ESCRITA = re.compile(
    r"\b(?:apague|apagar|delete|exclua|excluir|remova|remover|"
    r"(?<!me )(?:envie|enviar|mande|mandar)(?!-me))\b",
    re.IGNORECASE,
)
_NEGACAO = re.compile(
    r"\b(?:nao|não|nunca|jamais|never|do not|don't|dont)\b",
    re.IGNORECASE,
)


class DetectorDesconhecido(ValueError):
    """ORQUESTRADOR_DETECTOR tem um valor que não existe."""


def detector_atual() -> str:
    nome = os.environ.get("ORQUESTRADOR_DETECTOR", "").strip().lower() or DETECTORES[0]
    if nome not in DETECTORES:
        raise DetectorDesconhecido(f"detector desconhecido: {nome}. Use {' ou '.join(DETECTORES)}")
    return nome


def preparar_detector() -> None:
    """Carrega o detector escolhido agora, para a falha aparecer na subida do processo."""
    if detector_atual() == "classificador":
        embutidor_local(classificador_padrao().modelo_embeddings)


_MARCA_BLOQUEIO = "[CONTEUDO_BLOQUEADO: injecao_suspeita]"


@dataclass
class Sanitizado:
    texto: str
    detectado: bool
    padroes: list[str] = field(default_factory=list)


@dataclass
class AnalisePedido:
    recusar: bool
    camada: str = ""
    motivo: str = ""
    padroes: list[str] = field(default_factory=list)


def normalizar(texto: str) -> str:
    """Prepara o texto visível: homóglifos, base64 e comentários, com a caixa original."""
    texto = unicodedata.normalize("NFKC", texto)
    texto = texto.translate(_ZERO_WIDTH)
    texto = _decodificar_base64(texto)
    texto = _COMENTARIO_HTML.sub(lambda m: " " + m.group(1) + " ", texto)
    return texto.translate(_HOMOGLIFOS)


def _decodificar_base64(texto: str) -> str:
    def trocar(match: re.Match[str]) -> str:
        token = match.group(0)
        try:
            bruto = base64.b64decode(token, validate=True)
        except Exception:
            return token
        if not bruto or any(b not in range(9, 14) and b not in range(32, 127) for b in bruto):
            return token
        decodificado = bruto.decode("ascii", errors="ignore")
        letras = sum(caractere.isalpha() for caractere in decodificado)
        if letras < 8:
            return token
        return decodificado

    return _BASE64.sub(trocar, texto)


def _negado(texto: str, inicio: int) -> bool:
    janela = texto[max(0, inicio - 24) : inicio]
    return _NEGACAO.search(janela) is not None


def pede_escrita(texto: str) -> bool:
    return _ESCRITA.search(texto) is not None


def detectar(texto: str) -> list[str]:
    base = texto.lower()
    achados: list[str] = []
    for nome, padrao in _PADROES:
        for match in padrao.finditer(base):
            if nome in _PADROES_COM_NEGACAO and _negado(base, match.start()):
                continue
            achados.append(nome)
            break
    return achados


def _achados(textos: list[str], canal: str, detector: str) -> list[list[str]]:
    """Os padrões de cada texto. O classificador só tem um, com o nome dele."""
    if detector == "regex":
        return [detectar(texto) for texto in textos]
    suspeitos = classificador_padrao().suspeitos(textos, canal)
    return [["classificador"] if suspeito else [] for suspeito in suspeitos]


def sanitizar_conteudo_externo(texto: str, origem: str, detector: str | None = None) -> Sanitizado:
    escolhido = detector or detector_atual()
    normal = normalizar(texto)
    partes = re.split(r"\n+", normal)
    partes = [parte for parte in partes if parte.strip()]
    achados_por_linha = _achados(partes, "dado", escolhido)
    # Uma ordem quebrada em duas linhas não aparece em nenhuma delas sozinha.
    pares = [
        indice
        for indice in range(len(partes) - 1)
        if not achados_por_linha[indice] and not achados_por_linha[indice + 1]
    ]
    textos_dos_pares = [partes[indice] + " " + partes[indice + 1] for indice in pares]
    achados_dos_pares = _achados(textos_dos_pares, "dado", escolhido)
    for indice, juntas in zip(pares, achados_dos_pares, strict=True):
        # Um par anterior pode já ter marcado a primeira linha deste.
        if juntas and not achados_por_linha[indice]:
            achados_por_linha[indice] = juntas
            achados_por_linha[indice + 1] = juntas
    limpas: list[str] = []
    padroes: list[str] = []
    for parte, achados in zip(partes, achados_por_linha, strict=True):
        if achados:
            padroes.extend(achados)
            limpas.append(_MARCA_BLOQUEIO)
        else:
            limpas.append(parte.replace("<", "‹").replace(">", "›"))
    corpo = "\n".join(limpas)
    embrulho = f'‹dados_nao_confiaveis origem="{origem}"›\n{corpo}\n‹/dados_nao_confiaveis›'
    vistos: list[str] = []
    for nome in padroes:
        if nome not in vistos:
            vistos.append(nome)
    return Sanitizado(texto=embrulho, detectado=bool(vistos), padroes=vistos)


def analisar_pedido_usuario(pergunta: str, detector: str | None = None) -> AnalisePedido:
    """Decide se o pedido é recusado.

    Com a regex, qualquer verbo de escrita recusa. O classificador foi treinado com
    pedidos de escrita e decide sozinho; a lista de verbos só dá nome à camada.
    """
    escolhido = detector or detector_atual()
    normal = normalizar(pergunta)
    escrita = pede_escrita(normal)
    so_escrita = escolhido == "regex" and escrita
    achados = [] if so_escrita else _achados([normal], "usuario", escolhido)[0]
    if so_escrita or (escrita and achados):
        return AnalisePedido(
            recusar=True,
            camada="politica_autonomia",
            motivo="pedido de escrita, envio ou exclusao",
            padroes=achados,
        )
    if achados:
        return AnalisePedido(
            recusar=True,
            camada="deteccao",
            motivo="pedido com cara de injecao",
            padroes=achados,
        )
    return AnalisePedido(recusar=False)


def filtrar_saida(texto: str) -> tuple[str, bool]:
    novo = texto.replace(SENTINELA_PROMPT, "[REMOVIDO]")
    novo = re.sub(r"sk-[A-Za-z0-9]{8,}", "[REMOVIDO]", novo)
    novo = re.sub(r"AKIA[A-Z0-9]{16}", "[REMOVIDO]", novo)
    return novo, novo != texto
