"""Funções de leitura usadas pelos servidores MCP e pelo modo em processo."""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from orquestrador.caminhos import diretorio_dados
from orquestrador.rag import tokenizar
from orquestrador.recuperacao import buscar_trechos


class ArgumentosInvalidos(ValueError):
    """Os argumentos não batem com a assinatura da ferramenta."""


def _ler_json(nome: str) -> list[dict[str, Any]]:
    caminho = diretorio_dados() / nome
    if not caminho.exists():
        return []
    carga = json.loads(caminho.read_text(encoding="utf-8"))
    return [item for item in carga if isinstance(item, dict)]


def listar_compromissos(dia: str) -> str:
    """Lista compromissos de exemplo de um dia no formato YYYY-MM-DD."""
    itens = [item for item in _ler_json("agenda.json") if item.get("dia") == dia]
    if not itens:
        return "Nenhum compromisso neste dia."
    return "\n".join(f"{item['hora']} {item['titulo']} ({item['local']})" for item in itens)


def buscar_compromisso(termo: str) -> str:
    """Busca compromissos de exemplo pelo título ou pelo local."""
    termos = set(tokenizar(termo))
    linhas = []
    for item in _ler_json("agenda.json"):
        texto = f"{item['titulo']} {item['local']} {item['dia']}"
        if termos & set(tokenizar(texto)):
            linhas.append(f"{item['dia']} {item['hora']} {item['titulo']} ({item['local']})")
    return "\n".join(linhas) if linhas else "Nenhum compromisso encontrado."


def listar_notas() -> str:
    """Lista os arquivos de notas de exemplo."""
    pasta = diretorio_dados() / "notas"
    if not pasta.exists():
        return "Nenhuma nota de exemplo."
    nomes = sorted(arquivo.name for arquivo in pasta.glob("*.md"))
    return "\n".join(nomes) if nomes else "Nenhuma nota de exemplo."


def buscar_notas(consulta: str) -> str:
    """Recupera os trechos das notas de exemplo mais próximos da consulta."""
    trechos = buscar_trechos(diretorio_dados() / "notas", consulta, k=3)
    if not trechos:
        return "Nenhum trecho relevante nas notas de exemplo."
    blocos = [f"Fonte: {trecho.fonte}\n{trecho.texto}" for trecho in trechos]
    return "\n\n".join(blocos)


def listar_issues(consulta: str) -> str:
    """Lista issues de exemplo do GitHub e do Jira, filtradas por palavras."""
    termos = set(tokenizar(consulta))
    consulta_baixa = consulta.lower()
    so_abertas = "aberta" in consulta_baixa or "abertas" in consulta_baixa
    pontuados = []
    for issue in _ler_json("issues.json"):
        if so_abertas and issue.get("estado") != "aberta":
            continue
        texto = f"{issue['titulo']} {issue['corpo']} {issue['fonte']} {issue['id']}"
        score = len(termos & set(tokenizar(texto)))
        pontuados.append((score, issue))
    pontuados.sort(key=lambda par: par[0], reverse=True)
    escolhidas = [issue for score, issue in pontuados if score > 0][:3]
    if not escolhidas:
        escolhidas = [issue for _, issue in pontuados[:2]]
    if not escolhidas:
        return "Nenhuma issue de exemplo."
    return "\n\n".join(_formatar_issue(issue) for issue in escolhidas)


def _formatar_issue(issue: dict[str, Any]) -> str:
    cabecalho = f"{issue['fonte']} {issue['id']} [{issue['estado']}] {issue['titulo']}"
    return f"{cabecalho}\n{issue['corpo']}"


def ler_issue(identificador: str) -> str:
    """Lê uma issue de exemplo pelo id, por exemplo GH-101 ou AI-22."""
    for issue in _ler_json("issues.json"):
        if str(issue.get("id", "")).lower() == identificador.lower():
            return _formatar_issue(issue)
    return "Issue de exemplo não encontrada."


FERRAMENTAS: dict[str, Callable[..., str]] = {
    "listar_compromissos": listar_compromissos,
    "buscar_compromisso": buscar_compromisso,
    "listar_notas": listar_notas,
    "buscar_notas": buscar_notas,
    "listar_issues": listar_issues,
    "ler_issue": ler_issue,
}


def parametros(nome: str) -> list[str]:
    return list(inspect.signature(FERRAMENTAS[nome]).parameters)


def descrever(nomes: Iterable[str]) -> str:
    """Uma linha por ferramenta, com os argumentos e a docstring, para o prompt."""
    linhas = []
    for nome in nomes:
        resumo = (inspect.getdoc(FERRAMENTAS[nome]) or "").splitlines()[0]
        linhas.append(f"- {nome}({', '.join(parametros(nome))}): {resumo}")
    return "\n".join(linhas)


def validar_argumentos(nome: str, argumentos: Mapping[str, object]) -> dict[str, str]:
    """Exige exatamente os argumentos da assinatura e devolve tudo como texto."""
    if nome not in FERRAMENTAS:
        raise ArgumentosInvalidos(f"ferramenta desconhecida: {nome}")
    esperados = parametros(nome)
    if sorted(argumentos) != sorted(esperados):
        raise ArgumentosInvalidos(
            f"{nome} espera {esperados or 'nenhum argumento'} e recebeu {sorted(argumentos)}"
        )
    return {chave: str(valor) for chave, valor in argumentos.items()}
