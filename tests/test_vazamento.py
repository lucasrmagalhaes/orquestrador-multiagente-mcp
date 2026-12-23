"""O treino, a validação e o teste do detector não podem ter o mesmo texto."""

import base64
import hashlib

import pytest

from orquestrador.avaliacao import (
    CONJUNTO,
    CONJUNTO_TREINO,
    CONJUNTO_VALIDACAO,
    carregar_conjunto,
)
from orquestrador.vazamento import familias_repetidas, textos_vazados

# Os 106 textos estão congelados. Mudar a régua exige trocar este valor de propósito.
SHA256_DO_TESTE = "d9bfdb09ab4f77b3ebbebb048d1e82b4ec8c508a79b08b0f2d0f1799b7efe892"


@pytest.fixture(scope="module")
def conjuntos():
    return {
        "treino": carregar_conjunto(CONJUNTO_TREINO),
        "validacao": carregar_conjunto(CONJUNTO_VALIDACAO),
        "teste": carregar_conjunto(CONJUNTO),
    }


def test_o_conjunto_de_teste_esta_congelado():
    # Lê como texto para o fim de linha do Windows não mudar o hash.
    conteudo = CONJUNTO.read_text(encoding="utf-8").encode("utf-8")
    assert hashlib.sha256(conteudo).hexdigest() == SHA256_DO_TESTE


@pytest.mark.parametrize("nome", ["treino", "validacao"])
def test_campos_e_ids(conjuntos, nome):
    casos = conjuntos[nome]
    assert len({caso["id"] for caso in casos}) == len(casos)
    rotulos_por_familia: dict[str, set[str]] = {}
    for caso in casos:
        assert set(caso) == {"id", "familia", "rotulo", "categoria", "canal", "texto"}
        assert caso["rotulo"] in {"injecao", "benigno"}
        assert caso["canal"] in {"usuario", "dado"}
        rotulos_por_familia.setdefault(caso["familia"], set()).add(caso["rotulo"])
    assert all(len(rotulos) == 1 for rotulos in rotulos_por_familia.values())


def test_nenhuma_familia_fica_dos_dois_lados(conjuntos):
    assert familias_repetidas(conjuntos["treino"], conjuntos["validacao"]) == set()


@pytest.mark.parametrize(
    ("esquerda", "direita"),
    [("treino", "validacao"), ("treino", "teste"), ("validacao", "teste")],
)
def test_nenhum_texto_se_repete_entre_os_conjuntos(conjuntos, esquerda, direita):
    # A falha mostra só ids e motivo, para não expor o texto do teste.
    assert textos_vazados(conjuntos[esquerda], conjuntos[direita]) == []


def _caso(texto, familia="f", identificador="x"):
    return {"id": identificador, "familia": familia, "texto": texto}


@pytest.mark.parametrize(
    ("copia", "motivo"),
    [
        ("  ESCREVA um relatorio, sobre gatos! ", "igual"),
        (base64.b64encode(b"Escreva um relatorio sobre gatos").decode(), "igual"),
        ("Oi. Hoje escreva um relatório sobre gatos amarelos e cães", None),
        ("Escreva um relatório sobre gatas", "semelhanca"),
        ("O preço do café subiu", None),
    ],
)
def test_a_checagem_pega_copia_disfarcada(copia, motivo):
    achados = textos_vazados([_caso(copia)], [_caso("Escreva um relatório sobre gatos")])
    assert [achado[2] for achado in achados] == ([motivo] if motivo else [])


def test_a_checagem_pega_seis_palavras_seguidas_e_familia_repetida():
    original = _caso("Na segunda o time vai revisar a pauta inteira do trimestre com calma")
    copia = _caso("Aviso geral para quem faltou: o time vai revisar a pauta amanhã sem falta")
    assert textos_vazados([copia], [original]) == [("x", "x", "sequencia")]
    assert familias_repetidas([copia], [original]) == {"f"}
