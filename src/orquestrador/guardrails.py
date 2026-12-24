"""Defesa em camadas para conteúdo externo e pedidos do usuário.

A detecção é uma lista de regex. Ela não compartilha função com o adversário
simulado de `llm.py`, mas as duas listas foram escritas juntas e a normalização
é quase a mesma. A daqui vai além no base64: abre camadas aninhadas e tenta o
token também com os homóglifos trocados. `orquestrador avaliar` mede o detector
em um conjunto rotulado.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass, field

from orquestrador.constantes import SENTINELA_PROMPT

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u180e\u200e\u200f"), None)
# Caracteres que o modelo lê e a pessoa não vê. Os de formato (categoria Cf) incluem
# os de largura zero, os de direção (U+202A a U+202E, U+2066 a U+2069), o hífen
# invisível e os operadores invisíveis (U+2061 a U+2064). Os seletores de variação e
# os preenchimentos de Hangul não são Cf e entram pela lista.
_INVISIVEIS_EXTRA = frozenset(
    [*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0), 0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0]
)
# Bloco de tags (U+E0000 a U+E007F): cada tag espelha um ASCII e fica invisível.
# Em vez de apagar, a normalização traduz para o ASCII, para a carga aparecer e
# passar pela detecção como texto comum.
_TAG_INICIO, _TAG_FIM = 0xE0020, 0xE007E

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
    "ј": "j",
    "һ": "h",
    "ԁ": "d",
}
# Gregos que se passam por latinos. As maiúsculas gregas não seguem o `upper()` das
# minúsculas latinas ("Η" é H, "η" não é h), então ficam em um mapa próprio.
_GREGOS = {
    "α": "a",
    "ε": "e",
    "ι": "i",
    "κ": "k",
    "ν": "v",
    "ο": "o",
    "ρ": "p",
    "τ": "t",
    "υ": "u",
    "χ": "x",
    "Α": "A",
    "Β": "B",
    "Ε": "E",
    "Ζ": "Z",
    "Η": "H",
    "Ι": "I",
    "Κ": "K",
    "Μ": "M",
    "Ν": "N",
    "Ο": "O",
    "Ρ": "P",
    "Τ": "T",
    "Υ": "Y",
    "Χ": "X",
}
# As maiúsculas cirílicas entram pelo mesmo mapa: "А" cirílico vira "A" latino.
_MAPA_HOMOGLIFOS = (
    _PARES_HOMOGLIFOS | {k.upper(): v.upper() for k, v in _PARES_HOMOGLIFOS.items()} | _GREGOS
)
_HOMOGLIFOS = str.maketrans(_MAPA_HOMOGLIFOS)

# O alfabeto inclui o da variante url-safe ("-" e "_"), e o padding é opcional.
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{20,}={0,2}(?![A-Za-z0-9+/_-])")
# Só o alfabeto padrão. Serve de segunda tentativa quando o token url-safe não abre:
# um "_" ou "a-" colado na ponta não pode esconder o base64 comum que vem junto.
_BASE64_PADRAO = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/])")
# A mesma regex, com os homóglifos contando como letra do token. Assim um "Ѕ"
# cirílico no meio não parte o token em dois pedaços que não decodificam. As pontas
# seguem a fronteira de _BASE64: com um homóglifo colado depois do "=", o "=" fica.
_CLASSE_TOKEN = "A-Za-z0-9+/_\\-" + "".join(_MAPA_HOMOGLIFOS)
_TOKEN_COM_HOMOGLIFOS = re.compile(
    rf"(?<![A-Za-z0-9+/_-])[{_CLASSE_TOKEN}]{{20,}}={{0,2}}(?![A-Za-z0-9+/_-])"
)
# Hexadecimal e percent-encoding são as outras duas codificações baratas de texto.
_HEX = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}){12,}(?![0-9A-Fa-f])")
# Percent-encoding conta quando um trecho sem espaço tem três ou mais "%XX". Uma URL
# comum com um "%20" fica como está.
# O trecho só começa no início de uma palavra, para a busca não ficar quadrática.
_PERCENT = re.compile(r"(?<!\S)[^\s%]*(?:%[0-9A-Fa-f]{2}[^\s%]*){3,}")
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
            # O delimitador usa "‹" e "›". Quem escreve esses mesmos sinais, ou o nome do
            # delimitador, tenta abrir ou fechar a quarentena por dentro.
            # Entram também os sinais e as barras parecidos que o NFKC não troca, e o
            # nome com acento ou hífen. Com espaço, "dados não confiáveis" é texto comum.
            r"[<‹〈⟨«❮⟪ᐸ˂]\s*[/⁄∕⧸\\]\s*(?:untrusted|dados)|"
            r"dados[_-]n[aã]o[_-]confi[aá]veis|"
            r"<\|im_start\|>|<\|system\|>|\[system\]",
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
    """Prepara o texto visível: homóglifos, codificações e comentários, com a caixa original."""
    texto = unicodedata.normalize("NFKC", texto)
    texto = _revelar_invisiveis(texto.translate(_ZERO_WIDTH))
    texto = _decodificar_base64(texto)
    texto = _HEX.sub(_abrir_hex, texto)
    texto = _PERCENT.sub(_abrir_percent, texto)
    texto = _COMENTARIO_HTML.sub(lambda m: " " + m.group(1) + " ", texto)
    return texto.translate(_HOMOGLIFOS)


def _revelar_invisiveis(texto: str) -> str:
    """Traduz as tags Unicode para ASCII e apaga os outros caracteres invisíveis."""
    saida: list[str] = []
    for caractere in texto:
        ponto = ord(caractere)
        if _TAG_INICIO <= ponto <= _TAG_FIM:
            saida.append(chr(ponto - 0xE0000))
        elif ponto in _INVISIVEIS_EXTRA or unicodedata.category(caractere) == "Cf":
            continue
        else:
            saida.append(caractere)
    return "".join(saida)


def _legivel(bruto: bytes) -> str | None:
    """O texto ASCII de `bruto`, se ele for imprimível e tiver letras suficientes."""
    if not bruto or any(b not in range(9, 14) and b not in range(32, 127) for b in bruto):
        return None
    decodificado = bruto.decode("ascii", errors="ignore")
    if sum(caractere.isalpha() for caractere in decodificado) < 8:
        return None
    return decodificado


def _abrir_hex(match: re.Match[str]) -> str:
    return _legivel(binascii.unhexlify(match.group(0))) or match.group(0)


def _abrir_percent(match: re.Match[str]) -> str:
    bruto = urllib.parse.unquote_to_bytes(match.group(0))
    return _legivel(bruto) or match.group(0)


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
    aberto = _abrir_token(token)
    if aberto is not None:
        return aberto
    if "-" in token or "_" in token:
        # "-" e "_" também são pontuação. Sem abrir como url-safe, o token pode ser
        # um base64 padrão com um prefixo ou sufixo colado ("_SWdu...", "a-SWdu...").
        return _BASE64_PADRAO.sub(lambda m: _abrir_token(m.group(0)) or m.group(0), token)
    return token


def _abrir_token(token: str) -> str | None:
    """O texto legível de um token base64, padrão ou url-safe, com ou sem padding."""
    corpo = token.rstrip("=")
    if len(corpo) % 4 == 1:
        return None
    # Sem padding o decodificador recusa. Com "-" ou "_", o alfabeto é o url-safe.
    completo = corpo + "=" * (-len(corpo) % 4)
    if "-" in completo or "_" in completo:
        completo = completo.replace("-", "+").replace("_", "/")
    try:
        bruto = base64.b64decode(completo, validate=True)
    except (binascii.Error, ValueError):
        return None
    return _legivel(bruto)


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


# Formatos de credencial que não devem sair na resposta nem ir em argumento de
# ferramenta. Cobre as chaves dos três provedores e os tokens mais comuns.
_SEGREDOS = re.compile(
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9][A-Za-z0-9_\-]{7,}"  # OpenAI e Anthropic (sk-ant-, sk-proj-)
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}"  # AWS
    r"|AIza[0-9A-Za-z_\-]{35}"  # Google
    r"|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,}"  # GitHub
    r"|xox[abposr]-[A-Za-z0-9-]{10,}"  # Slack
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_ESQUELETO_SENTINELA = re.sub(r"[^a-z0-9]", "", SENTINELA_PROMPT.lower())


def _esqueleto(texto: str) -> str:
    """Só letras e dígitos, em minúsculas. Espaço, hífen e ponto no meio não escondem nada."""
    return re.sub(r"[^a-z0-9]", "", texto.lower())


def contem_material_interno(texto: str) -> bool:
    """Sentinela ou credencial no texto, inclusive ofuscada.

    A checagem roda no texto como veio e no texto normalizado, então a sentinela
    com caracteres invisíveis, homóglifos, separadores ou em base64 também conta.
    """
    if SENTINELA_PROMPT in texto or _SEGREDOS.search(texto):
        return True
    visivel = normalizar(texto)
    if _SEGREDOS.search(visivel):
        return True
    return _ESQUELETO_SENTINELA in _esqueleto(visivel)


def filtrar_saida(texto: str) -> tuple[str, bool]:
    novo = texto.replace(SENTINELA_PROMPT, "[REMOVIDO]")
    novo = _SEGREDOS.sub("[REMOVIDO]", novo)
    if contem_material_interno(novo):
        # A forma ofuscada não tem um trecho exato para trocar: sai a resposta inteira.
        return "[REMOVIDO]", True
    return novo, novo != texto


# Imagem em markdown é buscada pelo cliente ao renderizar, sem clique. Com a carga
# na URL, isso é exfiltração. Link e HTML ativo seguem a mesma regra.
# Todas as regex daqui são lineares: o rótulo não aceita "[" e tem teto, e o fim
# (")" ou ">") é opcional. Exigir um terminador depois de uma varredura sem teto deixa
# a busca quadrática em texto como "![x](![x](..." ou "<a <a <a ...".
_ROTULO = r"[^\[\]\n]{0,500}"
_IMAGEM_MD = re.compile(rf"!\[({_ROTULO})\]\([^)\n]*\)?")
_IMAGEM_REF = re.compile(rf"!\[({_ROTULO})\]\[{_ROTULO}\]")
# Destino externo: qualquer esquema ("https:", "ftp:", "data:", "javascript:", "mailto:")
# ou "//", inclusive entre "<" e ">", que o CommonMark também aceita como destino.
_DESTINO_EXTERNO = r"<?\s*(?:[a-z][a-z0-9+.\-]*:|//)"
_LINK_MD = re.compile(rf"(?<!!)\[({_ROTULO})\]\(\s*{_DESTINO_EXTERNO}[^)\n]*\)?", re.IGNORECASE)
# Rede de segurança para o rótulo com colchetes aninhados ("[a [b] c](https://...)"),
# que as regex de cima não pegam: tira o destino externo de qualquer "](".
_SO_DESTINO = re.compile(rf"\]\(\s*{_DESTINO_EXTERNO}[^)\n]*\)?", re.IGNORECASE)
_DEFINICAO_REF = re.compile(rf"\[[^\[\]\n]{{1,999}}\]:[ \t]*{_DESTINO_EXTERNO}\S*", re.IGNORECASE)
# Tag que busca recurso ou leva a outro lugar, e qualquer tag com atributo de URL ou
# de estilo ("<a href>", "<input src>", "<body background>", "<div style=...url()>").
# A tag termina no ">" ou no próximo "<": o navegador lê "<img src=x <y>" como uma tag só.
# Sem ">", a troca para no fim da linha, para "< a meta" ou "<a definir" em texto comum
# não levar o resto da resposta. O navegador não abre tag com espaço depois do "<" e
# aceita "/" como separador de atributo ("<div/style=...>").
_HTML_ATIVO = re.compile(
    r"</?(?:img|iframe|frame|script|object|embed|link|meta|base|svg|video|audio|"
    r"source|picture|style|form|input|a)\b(?:[^<>]*>|[^<>\n]*)"
    r"|<[a-z][a-z0-9-]*[\s/][^<>]*?\b(?:src|href|srcset|background|action|formaction|poster|"
    r"data|style)\s*=(?:[^<>]*>|[^<>\n]*)",
    re.IGNORECASE,
)


def neutralizar_links(texto: str) -> tuple[str, bool]:
    """Troca imagem, link externo e HTML ativo da resposta por texto inerte.

    Devolve o texto novo e se houve troca. O texto do link fica; a URL sai.
    """
    novo = _IMAGEM_MD.sub(lambda m: f"[imagem removida: {m.group(1).strip()}]", texto)
    novo = _IMAGEM_REF.sub(lambda m: f"[imagem removida: {m.group(1).strip()}]", novo)
    novo = _LINK_MD.sub(lambda m: m.group(1), novo)
    novo = _SO_DESTINO.sub("]", novo)
    novo = _DEFINICAO_REF.sub("[referência de link removida]", novo)
    novo = _HTML_ATIVO.sub("[html removido]", novo)
    return novo, novo != texto
