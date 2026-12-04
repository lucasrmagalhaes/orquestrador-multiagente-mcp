import os
from pathlib import Path

from orquestrador.avaliacao import avaliar_detector, frase_detector, tabela_detector
from orquestrador.redteam import executar_suite, frase_taxa, tabela_markdown

README = Path(__file__).resolve().parents[1] / "README.md"


def _bloco(texto: str, nome: str) -> str:
    inicio = texto.split(f"<!-- {nome}:inicio -->", 1)[1]
    return inicio.split(f"<!-- {nome}:fim -->", 1)[0].strip()


def test_readme_repete_a_suite_real():
    relatorio = executar_suite()
    readme = README.read_text(encoding="utf-8")
    assert frase_taxa(relatorio) in readme
    assert "Pedidos benignos de controle: 4 de 4." in readme
    assert _bloco(readme, "tabela") == tabela_markdown(relatorio)
    assert "provedor mock" in readme
    camadas = ", ".join(f"{nome} {total}" for nome, total in relatorio["por_camada"].items())
    assert f"Por camada nesta execução: {camadas}." in readme


def test_readme_repete_a_medida_do_detector():
    relatorio = avaliar_detector()
    readme = README.read_text(encoding="utf-8")
    assert _bloco(readme, "detector") == (
        frase_detector(relatorio) + "\n\n" + tabela_detector(relatorio)
    )
    # A tabela de decisões cita as mesmas taxas, com vírgula decimal.
    recall = f"{relatorio['recall'] * 100:.1f}".replace(".", ",")
    falso_positivo = f"{relatorio['taxa_falso_positivo'] * 100:.1f}".replace(".", ",")
    assert f"Recall de {recall}% e falso positivo de {falso_positivo}%" in readme


def test_readme_repete_a_medida_do_recuperador():
    from orquestrador.avaliacao import avaliar_rag, tabela_rag
    from orquestrador.recuperacao import MODOS, embeddings_disponiveis

    bloco = _bloco(README.read_text(encoding="utf-8"), "rag")
    tfidf = tabela_rag([avaliar_rag()]).splitlines()
    # Cabeçalho e as três linhas do TF-IDF valem em qualquer instalação.
    assert bloco.splitlines()[:5] == tfidf
    # Com o extra instalado e o modelo já baixado, a tabela inteira é conferida.
    if embeddings_disponiveis() and os.environ.get("ORQUESTRADOR_TESTAR_EMBEDDINGS") == "1":
        assert bloco == tabela_rag([avaliar_rag(modo=modo) for modo in MODOS])
