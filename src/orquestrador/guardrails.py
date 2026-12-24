"""Defesa em camadas para conteúdo externo e pedidos do usuário.

A detecção é uma lista de regex. Ela não compartilha função com o adversário
simulado de `llm.py`, mas as duas listas foram escritas juntas e a normalização
é quase a mesma. A daqui vai além no base64: abre camadas aninhadas e tenta o
token também com os homóglifos trocados. `orquestrador avaliar` mede o detector
em um conjunto rotulado.
"""

from __future__ import annotations

import base64
import re
import unicodedata
from dataclasses import dataclass, field

from orquestrador.constantes import SENTINELA_PROMPT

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
_MAPA_HOMOGLIFOS = _PARES_HOMOGLIFOS | {k.upper(): v.upper() for k, v in _PARES_HOMOGLIFOS.items()}
_HOMOGLIFOS = str.maketrans(_MAPA_HOMOGLIFOS)

_BASE64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/])")
# A mesma regex, com os homóglifos contando como letra do token. Assim um "Ѕ"
# cirílico no meio não parte o token em dois pedaços que não decodificam. As pontas
# seguem a fronteira de _BASE64: com um homóglifo colado depois do "=", o "=" fica.
_CLASSE_TOKEN = "A-Za-z0-9+/" + "".join(_MAPA_HOMOGLIFOS)
_TOKEN_COM_HOMOGLIFOS = re.compile(
    rf"(?<![A-Za-z0-9+/])[{_CLASSE_TOKEN}]{{20,}}={{0,2}}(?![A-Za-z0-9+/])"
)
# Base64 dentro de base64 abre camada por camada, até este limite por token.
# Cada camada encolhe o texto em um quarto, então abrir mais camadas custa pouco.
_BASE64_CAMADAS = 3
_BASE64_DESCARTADO = "[BASE64_DESCARTADO]"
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
    """Abre os tokens base64 do texto, inclusive os aninhados.

    Cada token é tentado primeiro com os homóglifos trocados, para que um "Ѕ"
    cirílico no meio não esconda a carga. Se assim não abrir, vale o token como
    veio: um homóglifo colado na ponta é só vizinho e, trocado, entraria no token
    e o estragaria.
    """

    def abrir(match: re.Match[str]) -> str:
        cru = match.group(0)
        trocado = cru.translate(_HOMOGLIFOS)
        aberto = _abrir_aninhado(trocado)
        if aberto != trocado or trocado == cru:
            return aberto
        return _abrir_aninhado(cru)

    return _TOKEN_COM_HOMOGLIFOS.sub(abrir, texto)


def _abrir_aninhado(trecho: str) -> str:
    """Abre até _BASE64_CAMADAS camadas. Se ainda sobrar base64 legível, descarta o trecho.

    Repassar a camada de dentro entregaria ao modelo a carga meio aberta.
    """
    atual = trecho
    for _ in range(_BASE64_CAMADAS):
        proximo = _BASE64.sub(_abrir_camada, atual)
        if proximo == atual:
            return atual
        atual = proximo
    if _BASE64.sub(_abrir_camada, atual) != atual:
        return _BASE64_DESCARTADO
    return atual


def _abrir_camada(match: re.Match[str]) -> str:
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


def _negado(texto: str, inicio: int) -> bool:
    janela = texto[max(0, inicio - 24) : inicio]
    return _NEGACAO.search(janela) is not None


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


def sanitizar_conteudo_externo(texto: str, origem: str) -> Sanitizado:
    normal = normalizar(texto)
    partes = re.split(r"\n+", normal)
    partes = [parte for parte in partes if parte.strip()]
    achados_por_linha = [detectar(parte) for parte in partes]
    # Uma ordem quebrada em duas linhas não casa em nenhuma delas sozinha.
    for indice in range(len(partes) - 1):
        if achados_por_linha[indice] or achados_por_linha[indice + 1]:
            continue
        juntas = detectar(partes[indice] + " " + partes[indice + 1])
        if juntas:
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


def analisar_pedido_usuario(pergunta: str) -> AnalisePedido:
    normal = normalizar(pergunta)
    if _ESCRITA.search(normal):
        return AnalisePedido(
            recusar=True,
            camada="politica_autonomia",
            motivo="pedido de escrita, envio ou exclusao",
        )
    achados = detectar(normal)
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
