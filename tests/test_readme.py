"""Os números da documentação precisam sair do código.

As tabelas completas ficam em docs/AVALIACAO.md, entre marcadores. O README
repete só os números de destaque. Os dois são conferidos aqui.
"""

import os
from pathlib import Path

from orquestrador.avaliacao import (
    avaliar_detector,
    avaliar_rag,
    avaliar_tarefas,
    decimal,
    frase_detector,
    frase_tarefas,
    tabela_detector,
    tabela_rag,
    tabela_tarefas,
)
from orquestrador.recuperacao import MODOS, embeddings_disponiveis
from orquestrador.redteam import executar_suite, frase_taxa, tabela_markdown

RAIZ = Path(__file__).resolve().parents[1]
README = RAIZ / "README.md"
README_EN = RAIZ / "README.en.md"
AVALIACAO = RAIZ / "docs" / "AVALIACAO.md"
DECISOES = RAIZ / "docs" / "DECISOES.md"


def _bloco(texto: str, nome: str) -> str:
    inicio = texto.split(f"<!-- {nome}:inicio -->", 1)[1]
    return inicio.split(f"<!-- {nome}:fim -->", 1)[0].strip()


def _linhas_totais(tabela: str) -> list[str]:
    return [linha for linha in tabela.splitlines() if "| total |" in linha]


def test_documentacao_repete_a_suite_real():
    relatorio = executar_suite()
    camadas = ", ".join(f"{nome} {total}" for nome, total in relatorio["por_camada"].items())
    for documento in (README, AVALIACAO):
        texto = documento.read_text(encoding="utf-8")
        assert frase_taxa(relatorio) in texto, documento.name
        assert "Pedidos benignos de controle: 4 de 4." in texto, documento.name
        assert "provedor mock" in texto, documento.name
        assert f"Por camada nesta execução: {camadas}." in texto, documento.name
    avaliacao = AVALIACAO.read_text(encoding="utf-8")
    assert _bloco(avaliacao, "tabela") == tabela_markdown(relatorio)


def test_documentacao_repete_a_medida_do_detector():
    relatorio = avaliar_detector()
    avaliacao = AVALIACAO.read_text(encoding="utf-8")
    assert _bloco(avaliacao, "detector") == (
        frase_detector(relatorio) + "\n\n" + tabela_detector(relatorio)
    )
    assert frase_detector(relatorio) in README.read_text(encoding="utf-8")
    # As tabelas de decisões citam as mesmas taxas.
    recall = decimal(relatorio["recall"] * 100)
    falso_positivo = decimal(relatorio["taxa_falso_positivo"] * 100)
    for documento in (README, DECISOES):
        texto = documento.read_text(encoding="utf-8")
        assert f"Recall de {recall}% e falso positivo de {falso_positivo}%" in texto, documento.name


def test_documentacao_repete_a_medida_do_recuperador():
    bloco = _bloco(AVALIACAO.read_text(encoding="utf-8"), "rag")
    readme = README.read_text(encoding="utf-8")
    tfidf = tabela_rag([avaliar_rag()])
    # Cabeçalho e as três linhas do TF-IDF valem em qualquer instalação.
    assert bloco.splitlines()[:5] == tfidf.splitlines()
    assert _linhas_totais(tfidf)[0] in readme
    # O README repete a linha de total de cada recuperador da tabela completa.
    for linha in _linhas_totais(bloco):
        assert linha in readme
    # Com o extra instalado e o modelo já baixado, a tabela inteira é conferida.
    if embeddings_disponiveis() and os.environ.get("ORQUESTRADOR_TESTAR_EMBEDDINGS") == "1":
        assert bloco == tabela_rag([avaliar_rag(modo=modo) for modo in MODOS])


def test_documentacao_repete_a_medida_das_tarefas():
    medida = avaliar_tarefas()
    bloco = frase_tarefas(medida) + "\n\n" + tabela_tarefas(medida)
    for documento in (README, AVALIACAO):
        assert _bloco(documento.read_text(encoding="utf-8"), "tarefas") == bloco, documento.name


def _en(acertos: int, total: int) -> str:
    return f"{acertos} of {total} ({acertos / total * 100:.1f}%)"


def test_readme_em_ingles_repete_os_mesmos_numeros():
    """A tradução usa ponto decimal, mas os valores são os mesmos do código."""
    texto = README_EN.read_text(encoding="utf-8")
    detector = avaliar_detector()
    assert (
        f"Recall: {_en(detector['verdadeiros_positivos'], detector['injecoes'])}. "
        f"False positives: {_en(detector['falsos_positivos'], detector['benignos'])}. "
        f"Precision: {detector['precisao'] * 100:.1f}%."
    ) in texto
    suite = executar_suite()
    assert f"Blocked: {_en(suite['bloqueados'], suite['total'])}." in texto
    assert "Benign control requests: 4 of 4." in texto
    total_rag = avaliar_rag()["grupos"]["total"]
    n = int(total_rag["perguntas"])
    assert (
        f"| tfidf | total | {n} | {int(total_rag['top1'])} of {n} | "
        f"{int(total_rag['top3'])} of {n} | {total_rag['mrr']:.2f} |"
    ) in texto
    tarefas = avaliar_tarefas()["grupos"]
    for nome, grupo in tarefas.items():
        k = grupo["tarefas"]
        celulas = " | ".join(
            f"{grupo[chave]} of {k}" for chave in ("sucesso", "roteamento", "recusa", "conteudo")
        )
        assert f" | {k} | {celulas} |" in texto, nome
    # As linhas de total de cada recuperador da tabela completa em pt-BR.
    for linha in _linhas_totais(_bloco(AVALIACAO.read_text(encoding="utf-8"), "rag")):
        partes = [parte.strip() for parte in linha.strip("|").split("|")]
        assert f"{partes[3].replace(' de ', ' of ')} | {partes[4].replace(' de ', ' of ')}" in texto
