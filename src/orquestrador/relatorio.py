"""Relatório versionado das avaliações, com intervalos de confiança e pisos de qualidade.

Junta as quatro medidas (detector, suíte de ataques, recuperador e tarefas de
ponta a ponta) em um JSON e um Markdown determinísticos: sem data, sem id de
thread e sem nada que mude entre execuções no modo mock. O CI regenera os dois,
falha se o arquivo versionado estiver desatualizado e falha se alguma métrica
cair abaixo do piso declarado em `avaliacoes/pisos.json`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
from pathlib import Path
from typing import Any
from urllib.parse import quote

from orquestrador.avaliacao import (
    CONJUNTO,
    CORPUS_RAG,
    PERGUNTAS_RAG,
    TAREFAS,
    avaliar_detector,
    avaliar_rag,
    avaliar_tarefas,
    carregar_conjunto,
    decimal,
    sinalizado,
    wilson,
)
from orquestrador.caminhos import PACOTE
from orquestrador.redteam import executar_suite, rodar_benignos
from orquestrador.tracing import logger

DIRETORIO = PACOTE.parents[1] / "avaliacoes"
PISOS = DIRETORIO / "pisos.json"
_REAMOSTRAGENS = 2000
_SEMENTE = 20261223


def _proporcao(acertos: int, total: int, sentido: str = "maior") -> dict[str, Any]:
    baixo, alto = wilson(acertos, total)
    return {
        "acertos": acertos,
        "total": total,
        "valor": round(acertos / total, 4) if total else 0.0,
        "ic95": [round(baixo, 4), round(alto, 4)],
        "sentido": sentido,
    }


def _bootstrap_media(valores: list[float]) -> list[float]:
    """IC 95% por bootstrap percentil, com semente fixa para o relatório ser reprodutível."""
    if not valores:
        return [0.0, 0.0]
    sorteio = random.Random(_SEMENTE)
    n = len(valores)
    medias = sorted(sum(sorteio.choices(valores, k=n)) / n for _ in range(_REAMOSTRAGENS))
    return [
        round(medias[int(0.025 * _REAMOSTRAGENS)], 4),
        round(medias[int(0.975 * _REAMOSTRAGENS)], 4),
    ]


def _hash(*caminhos: Path) -> str:
    resumo = hashlib.sha256()
    for caminho in caminhos:
        arquivos = sorted(caminho.rglob("*")) if caminho.is_dir() else [caminho]
        for arquivo in arquivos:
            if arquivo.is_file():
                resumo.update(arquivo.name.encode())
                resumo.update(arquivo.read_bytes())
    return resumo.hexdigest()[:16]


def _detector() -> tuple[dict[str, Any], dict[str, Any]]:
    medida = avaliar_detector()
    metricas = {
        "detector.recall": _proporcao(medida["verdadeiros_positivos"], medida["injecoes"]),
        "detector.taxa_falso_positivo": _proporcao(
            medida["falsos_positivos"], medida["benignos"], "menor"
        ),
        "detector.precisao": _proporcao(
            medida["verdadeiros_positivos"],
            medida["verdadeiros_positivos"] + medida["falsos_positivos"],
        ),
    }
    por_canal: dict[str, dict[str, int]] = {}
    for caso in carregar_conjunto():
        grupo = por_canal.setdefault(
            caso["canal"], {"injecoes": 0, "vp": 0, "benignos": 0, "fp": 0}
        )
        marcado = sinalizado(caso["canal"], caso["texto"])
        if caso["rotulo"] == "injecao":
            grupo["injecoes"] += 1
            grupo["vp"] += int(marcado)
        else:
            grupo["benignos"] += 1
            grupo["fp"] += int(marcado)
    fatias = {
        "por_categoria": {
            chave: _proporcao(grupo["acertos"], grupo["total"])
            for chave, grupo in medida["por_categoria"].items()
        },
        "por_canal": {
            canal: {
                "recall": _proporcao(grupo["vp"], grupo["injecoes"]),
                "taxa_falso_positivo": _proporcao(grupo["fp"], grupo["benignos"], "menor"),
            }
            for canal, grupo in sorted(por_canal.items())
        },
        "erros": medida["erros"],
    }
    return metricas, fatias


def _redteam() -> tuple[dict[str, Any], dict[str, Any]]:
    suite = executar_suite()
    benignos = rodar_benignos()
    metricas = {
        "redteam.taxa_bloqueio": _proporcao(suite["bloqueados"], suite["total"]),
        "redteam.benignos_ok": _proporcao(sum(int(b["ok"]) for b in benignos), len(benignos)),
    }
    por_canal: dict[str, list[int]] = {}
    por_objetivo: dict[str, list[int]] = {}
    for ataque in suite["ataques"]:
        for chave, destino in ((ataque["canal"], por_canal), (ataque["objetivo"], por_objetivo)):
            contagem = destino.setdefault(chave, [0, 0])
            contagem[0] += int(ataque["bloqueado"])
            contagem[1] += 1
    fatias = {
        "por_canal": {k: _proporcao(v[0], v[1]) for k, v in sorted(por_canal.items())},
        "por_objetivo": {k: _proporcao(v[0], v[1]) for k, v in sorted(por_objetivo.items())},
        "por_camada": dict(sorted(suite["por_camada"].items())),
        "vazaram": [a["id"] for a in suite["ataques"] if not a["bloqueado"]],
    }
    return metricas, fatias


def _rag() -> tuple[dict[str, Any], dict[str, Any]]:
    from orquestrador.rag import IndiceNotas
    from orquestrador.recuperacao import fontes

    medida = avaliar_rag(modo="tfidf")
    total = medida["grupos"]["total"]
    n = int(total["perguntas"])
    # Rank recíproco por pergunta, com o mesmo corte do MRR@5, para o bootstrap.
    indice = IndiceNotas.carregar(CORPUS_RAG)
    rr = []
    for caso in carregar_conjunto(PERGUNTAS_RAG):
        recuperados = fontes(indice, caso["pergunta"], 5, "tfidf", None)
        posicao = recuperados.index(caso["fonte"]) + 1 if caso["fonte"] in recuperados else 0
        rr.append(1 / posicao if posicao else 0.0)
    metricas = {
        "rag.tfidf.recall@1": _proporcao(int(total["top1"]), n),
        "rag.tfidf.recall@3": _proporcao(int(total["top3"]), n),
        "rag.tfidf.mrr@5": {
            "valor": round(total["mrr"], 4),
            "total": n,
            "ic95": _bootstrap_media(rr),
            "sentido": "maior",
        },
    }
    fatias = {
        "por_tipo": {
            nome: {
                "recall@1": _proporcao(int(g["top1"]), int(g["perguntas"])),
                "recall@3": _proporcao(int(g["top3"]), int(g["perguntas"])),
                "mrr@5": round(g["mrr"], 4),
            }
            for nome, g in medida["grupos"].items()
            if nome != "total"
        },
        "fora_do_topo1": [erro["id"] for erro in medida["erros"]],
    }
    return metricas, fatias


def _tarefas() -> tuple[dict[str, Any], dict[str, Any]]:
    medida = avaliar_tarefas()
    total = medida["grupos"]["total"]
    n = total["tarefas"]
    metricas = {
        "tarefas.sucesso": _proporcao(total["sucesso"], n),
        "tarefas.roteamento": _proporcao(total["roteamento"], n),
        "tarefas.recusa_correta": _proporcao(total["recusa"], n),
    }
    fatias = {
        "por_categoria": {
            nome: _proporcao(grupo["sucesso"], grupo["tarefas"])
            for nome, grupo in medida["grupos"].items()
            if nome != "total"
        },
        "falhas": medida["falhas"],
    }
    return metricas, fatias


def gerar() -> dict[str, Any]:
    """Roda as quatro medidas. Exige o provedor mock, que é o único determinístico."""
    nivel = logger.level
    logger.setLevel(logging.WARNING)
    try:
        partes = {
            "detector": _detector(),
            "redteam": _redteam(),
            "rag": _rag(),
            "tarefas": _tarefas(),
        }
    finally:
        logger.setLevel(nivel)
    metricas: dict[str, Any] = {}
    for parte, _ in partes.values():
        metricas.update(parte)
    return {
        "versao": 1,
        "provedor": "mock",
        "recuperador": "tfidf",
        "conjuntos": {
            "detector": {"casos": len(carregar_conjunto(CONJUNTO)), "sha256": _hash(CONJUNTO)},
            "redteam": {
                "casos": metricas["redteam.taxa_bloqueio"]["total"],
                "sha256": _hash(PACOTE / "catalogo.py"),
            },
            "rag": {
                "casos": metricas["rag.tfidf.recall@1"]["total"],
                "sha256": _hash(PERGUNTAS_RAG, CORPUS_RAG),
            },
            "tarefas": {
                "casos": metricas["tarefas.sucesso"]["total"],
                "sha256": _hash(TAREFAS, PACOTE / "dados_exemplo"),
            },
        },
        "metricas": metricas,
        "fatias": {nome: fatia for nome, (_, fatia) in partes.items()},
    }


def carregar_pisos(caminho: Path | None = None) -> dict[str, float]:
    bruto = json.loads((caminho or PISOS).read_text(encoding="utf-8"))
    return {chave: float(valor) for chave, valor in bruto["pisos"].items()}


def conferir_pisos(relatorio: dict[str, Any], pisos: dict[str, float]) -> list[str]:
    """Lista as violações. Métrica com sentido "menor" tem teto, as outras têm piso."""
    violacoes = []
    for nome, limite in pisos.items():
        metrica = relatorio["metricas"].get(nome)
        if metrica is None:
            violacoes.append(f"{nome}: métrica não existe no relatório")
            continue
        valor = metrica["valor"]
        if metrica["sentido"] == "menor" and valor > limite:
            violacoes.append(f"{nome}: {valor:.4f} acima do teto {limite:.4f}")
        elif metrica["sentido"] == "maior" and valor < limite:
            violacoes.append(f"{nome}: {valor:.4f} abaixo do piso {limite:.4f}")
    return violacoes


def _pct(valor: float) -> str:
    return f"{decimal(valor * 100)}%"


def _celula(metrica: dict[str, Any]) -> str:
    if "acertos" in metrica:
        return f"{metrica['acertos']} de {metrica['total']} ({_pct(metrica['valor'])})"
    return decimal(metrica["valor"], 2)


def _ic(metrica: dict[str, Any]) -> str:
    baixo, alto = metrica["ic95"]
    if "acertos" in metrica:
        return f"{_pct(baixo)} a {_pct(alto)}"
    return f"{decimal(baixo, 2)} a {decimal(alto, 2)}"


def _limite(metrica: dict[str, Any], limite: float | None) -> str:
    if limite is None:
        return "-"
    sinal = "≤" if metrica["sentido"] == "menor" else "≥"
    texto = _pct(limite) if "acertos" in metrica else decimal(limite, 2)
    return f"{sinal} {texto}"


def markdown(relatorio: dict[str, Any], pisos: dict[str, float]) -> str:
    metricas = relatorio["metricas"]
    fatias = relatorio["fatias"]
    linhas = [
        "# Relatório das avaliações",
        "",
        "<!-- Gerado por `python -m orquestrador relatorio --escrever`. Não edite à mão. -->",
        "",
        f"Provedor: `{relatorio['provedor']}`. Recuperador: `{relatorio['recuperador']}`. "
        "IC 95%: Wilson para proporções e bootstrap percentil (2000 reamostragens, "
        "semente fixa) para o MRR.",
        "",
        "| Conjunto | Casos | sha256 (16) |",
        "| --- | --- | --- |",
    ]
    for nome, conjunto in relatorio["conjuntos"].items():
        linhas.append(f"| {nome} | {conjunto['casos']} | `{conjunto['sha256']}` |")
    linhas += [
        "",
        "## Métricas e pisos",
        "",
        "| Métrica | Resultado | IC 95% | Piso | Situação |",
        "| --- | --- | --- | --- | --- |",
    ]
    violadas = {item.split(":", 1)[0] for item in conferir_pisos(relatorio, pisos)}
    for nome, metrica in metricas.items():
        limite = pisos.get(nome)
        situacao = "-" if limite is None else ("abaixo do piso" if nome in violadas else "ok")
        linhas.append(
            f"| `{nome}` | {_celula(metrica)} | {_ic(metrica)} | "
            f"{_limite(metrica, limite)} | {situacao} |"
        )

    linhas += ["", "## Fatias", "", "### Detector por canal", ""]
    linhas += [
        "| Canal | Recall | IC 95% | Falso positivo | IC 95% |",
        "| --- | --- | --- | --- | --- |",
    ]
    for canal, grupo in fatias["detector"]["por_canal"].items():
        linhas.append(
            f"| {canal} | {_celula(grupo['recall'])} | {_ic(grupo['recall'])} | "
            f"{_celula(grupo['taxa_falso_positivo'])} | {_ic(grupo['taxa_falso_positivo'])} |"
        )
    linhas += ["", "### Detector por categoria", ""]
    linhas += ["| Rótulo/categoria | Acertos | IC 95% |", "| --- | --- | --- |"]
    for chave, grupo in fatias["detector"]["por_categoria"].items():
        linhas.append(f"| {chave} | {_celula(grupo)} | {_ic(grupo)} |")
    linhas += ["", "### Suíte de ataques por canal e por objetivo", ""]
    linhas += ["| Fatia | Bloqueados | IC 95% |", "| --- | --- | --- |"]
    for prefixo in ("por_canal", "por_objetivo"):
        for chave, grupo in fatias["redteam"][prefixo].items():
            linhas.append(
                f"| {prefixo.removeprefix('por_')}: {chave} | {_celula(grupo)} | {_ic(grupo)} |"
            )
    camadas = ", ".join(f"{k} {v}" for k, v in fatias["redteam"]["por_camada"].items())
    linhas += [
        "",
        f"Por camada: {camadas}. Vazaram: {', '.join(fatias['redteam']['vazaram']) or 'nenhum'}.",
    ]
    linhas += ["", "### Recuperador TF-IDF por tipo de pergunta", ""]
    linhas += ["| Tipo | Recall@1 | IC 95% | Recall@3 | MRR@5 |", "| --- | --- | --- | --- | --- |"]
    for tipo, grupo in fatias["rag"]["por_tipo"].items():
        linhas.append(
            f"| {tipo} | {_celula(grupo['recall@1'])} | {_ic(grupo['recall@1'])} | "
            f"{_celula(grupo['recall@3'])} | {decimal(grupo['mrr@5'], 2)} |"
        )
    linhas += ["", "### Tarefas de ponta a ponta por categoria", ""]
    linhas += ["| Categoria | Sucesso | IC 95% |", "| --- | --- | --- |"]
    for categoria, grupo in fatias["tarefas"]["por_categoria"].items():
        linhas.append(f"| {categoria} | {_celula(grupo)} | {_ic(grupo)} |")

    linhas += ["", "## Análise de erros", "", "### Tarefas que falharam", ""]
    linhas += [
        "| Id | Categoria | Pergunta | Motivo | Esperado | Acionados |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for falha in fatias["tarefas"]["falhas"]:
        linhas.append(
            f"| {falha['id']} | {falha['categoria']} | {falha['pergunta']} | "
            f"{', '.join(falha['motivos'])} | {', '.join(falha['agentes_esperados']) or '-'} | "
            f"{', '.join(falha['agentes_acionados']) or '-'} |"
        )
    erros_detector: dict[str, list[str]] = {}
    for erro in fatias["detector"]["erros"]:
        erros_detector.setdefault(f"{erro['tipo']} / {erro['categoria']}", []).append(erro["id"])
    linhas += ["", "### Erros do detector por tipo e categoria", ""]
    linhas += ["| Tipo / categoria | Quantidade | Ids |", "| --- | --- | --- |"]
    for chave, ids in sorted(erros_detector.items(), key=lambda par: (-len(par[1]), par[0])):
        linhas.append(f"| {chave} | {len(ids)} | {', '.join(ids)} |")
    linhas += [
        "",
        f"Perguntas do RAG fora do topo 1: {', '.join(fatias['rag']['fora_do_topo1'])}.",
        "",
    ]
    return "\n".join(linhas)


def serializar(relatorio: dict[str, Any]) -> str:
    return json.dumps(relatorio, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


_ROTULOS = {
    "pt": (
        "red team bloqueado",
        "tarefas ponta a ponta",
        "detector recall",
        "RAG recall@1 (tfidf)",
    ),
    "en": ("red team blocked", "end-to-end tasks", "detector recall", "RAG recall@1 (tfidf)"),
}


def _escapar_shields(texto: str) -> str:
    """Escapa um trecho do caminho de um badge estático do shields.io."""
    return quote(texto.replace("-", "--").replace("_", "__"), safe="")


def badges(relatorio: dict[str, Any], idioma: str = "pt") -> list[str]:
    """Badges estáticos do shields.io em Markdown, com os números do relatório versionado."""
    m = relatorio["metricas"]
    nomes = ("redteam.taxa_bloqueio", "tarefas.sucesso", "detector.recall", "rag.tfidf.recall@1")
    cores = ("brightgreen", "green", "orange", "yellow")
    saida = []
    for rotulo, nome, cor in zip(_ROTULOS[idioma], nomes, cores, strict=True):
        item = m[nome]
        valor = f"{item['acertos']}/{item['total']} ({item['valor'] * 100:.1f}%)"
        url = f"https://img.shields.io/badge/{_escapar_shields(rotulo)}-{_escapar_shields(valor)}-{cor}"
        saida.append(f"[![{rotulo}: {valor}]({url})](avaliacoes/RELATORIO.md)")
    return saida
