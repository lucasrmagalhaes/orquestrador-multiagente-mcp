"""Os números da documentação precisam sair do código.

As tabelas completas ficam em docs/AVALIACAO.md, entre marcadores. O README
repete só os números de destaque. Os dois são conferidos aqui.
"""

import os
from pathlib import Path

from orquestrador.avaliacao import (
    avaliar_detector,
    avaliar_rag,
    decimal,
    tabela_comparativa,
    tabela_detector,
    tabela_rag,
)
from orquestrador.guardrails import DETECTORES
from orquestrador.recuperacao import MODOS, embeddings_disponiveis
from orquestrador.redteam import executar_suite, frase_taxa, tabela_markdown

RAIZ = Path(__file__).resolve().parents[1]
README = RAIZ / "README.md"
AVALIACAO = RAIZ / "docs" / "AVALIACAO.md"
DECISOES = RAIZ / "docs" / "DECISOES.md"


def _bloco(texto: str, nome: str) -> str:
    inicio = texto.split(f"<!-- {nome}:inicio -->", 1)[1]
    return inicio.split(f"<!-- {nome}:fim -->", 1)[0].strip()


def _linhas_totais(tabela: str) -> list[str]:
    return [linha for linha in tabela.splitlines() if "| total |" in linha]


def test_documentacao_repete_a_suite_real(classificador_real):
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


def test_documentacao_repete_a_medida_do_detector(classificador_real):
    relatorios = {nome: avaliar_detector(detector=nome) for nome in DETECTORES}
    relatorio = relatorios[DETECTORES[0]]
    comparativa = tabela_comparativa(relatorios)
    avaliacao = AVALIACAO.read_text(encoding="utf-8")
    assert _bloco(avaliacao, "detector") == (comparativa + "\n\n" + tabela_detector(relatorios))
    assert comparativa in README.read_text(encoding="utf-8")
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
