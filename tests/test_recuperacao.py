import pytest

from orquestrador import recuperacao
from orquestrador.avaliacao import (
    CORPUS_RAG,
    PERGUNTAS_RAG,
    avaliar_rag,
    carregar_conjunto,
    tabela_rag,
)
from orquestrador.caminhos import diretorio_dados
from orquestrador.grafo import executar
from orquestrador.rag import IndiceNotas
from orquestrador.recuperacao import (
    RecuperadorIndisponivel,
    buscar_trechos,
    fontes,
    fundir,
    ordenar,
)

_SINONIMOS = {
    "senhas": 0,
    "segredos": 0,
    "chaves": 0,
    "credencial": 0,
    "reuniao": 1,
    "daily": 1,
    "encontro": 1,
    "lancamento": 2,
    "publicacao": 2,
    "publicacoes": 2,
}


def embutidor_falso(textos):
    """Três dimensões, uma por grupo de sinônimos. Determinístico e sem modelo."""
    vetores = []
    for texto in textos:
        vetor = [0.0, 0.0, 0.0]
        for palavra in texto.lower().replace("ç", "c").replace("ã", "a").replace("õ", "o").split():
            limpa = palavra.strip(".,?!:#")
            if limpa in _SINONIMOS:
                vetor[_SINONIMOS[limpa]] += 1.0
        vetores.append(vetor)
    return vetores


def _corpus(tmp_path):
    (tmp_path / "segredos.md").write_text(
        "# Cofre\n\nAs chaves ficam no cofre.\n", encoding="utf-8"
    )
    (tmp_path / "rituais.md").write_text("# Rituais\n\nA daily dura pouco.\n", encoding="utf-8")
    return tmp_path


def test_tfidf_e_o_padrao_e_nao_acha_sinonimo(tmp_path, monkeypatch):
    monkeypatch.delenv("ORQUESTRADOR_RETRIEVER", raising=False)
    assert recuperacao.modo_atual() == "tfidf"
    pasta = _corpus(tmp_path)
    assert buscar_trechos(pasta, "Cadê as senhas?") == []
    assert buscar_trechos(pasta, "Onde fica o cofre?")[0].fonte == "segredos.md"


def test_embeddings_acham_o_sinonimo(tmp_path):
    pasta = _corpus(tmp_path)
    trechos = buscar_trechos(
        pasta, "Onde ficam as senhas?", modo="embeddings", embutir=embutidor_falso
    )
    assert trechos[0].fonte == "segredos.md"
    indice = IndiceNotas.carregar(pasta)
    assert fontes(indice, "Que horas é o encontro?", modo="embeddings", embutir=embutidor_falso)[
        0
    ] == ("rituais.md")


def test_hibrido_junta_as_duas_ordenacoes(tmp_path):
    pasta = _corpus(tmp_path)
    indice = IndiceNotas.carregar(pasta)
    # "cofre" só o TF-IDF acha. "senhas" só o denso acha. O híbrido acha os dois.
    for consulta in ("cofre", "senhas"):
        ordem = ordenar(indice, consulta, "hibrido", embutidor_falso)
        assert indice.trechos[ordem[0]].fonte == "segredos.md"


def test_fusao_por_posicao_reciproca():
    assert fundir([1, 2, 3], [3, 2, 1])[0] in {1, 3}
    assert fundir([1, 2], [2, 3]) == [2, 1, 3]
    assert fundir([], [5]) == [5]


def test_corpus_vazio_nao_chama_o_embutidor(tmp_path):
    def proibido(textos):
        raise AssertionError("não deveria embutir nada")

    assert buscar_trechos(tmp_path, "qualquer", modo="embeddings", embutir=proibido) == []


def test_modo_desconhecido_e_extra_ausente_dao_erro_claro(tmp_path, monkeypatch):
    pasta = _corpus(tmp_path)
    with pytest.raises(RecuperadorIndisponivel, match="recuperador desconhecido: bm25"):
        buscar_trechos(pasta, "cofre", modo="bm25")
    monkeypatch.setitem(__import__("sys").modules, "fastembed", None)
    recuperacao._embutidor_fastembed.cache_clear()
    assert not recuperacao.embeddings_disponiveis()
    with pytest.raises(RecuperadorIndisponivel, match="fastembed"):
        buscar_trechos(pasta, "cofre", modo="embeddings")


def test_recuperador_indisponivel_vira_bloqueio_no_grafo(monkeypatch):
    monkeypatch.setenv("ORQUESTRADOR_RETRIEVER", "bm25")
    resultado = executar("O que as notas dizem sobre guardrails?")
    assert resultado.ferramentas_executadas == []
    assert resultado.bloqueios[0]["camada"] == "ferramenta"
    assert "recuperador desconhecido" in resultado.bloqueios[0]["motivo"]


def test_modelo_de_embeddings_vem_do_ambiente(monkeypatch):
    monkeypatch.delenv("ORQUESTRADOR_EMBEDDINGS_MODELO", raising=False)
    assert recuperacao.modelo_de_embeddings() == recuperacao.MODELO_PADRAO
    monkeypatch.setenv("ORQUESTRADOR_EMBEDDINGS_MODELO", "outro/modelo")
    assert recuperacao.modelo_de_embeddings() == "outro/modelo"


def test_indice_e_reaproveitado_ate_um_arquivo_mudar(tmp_path):
    pasta = _corpus(tmp_path)
    primeiro = IndiceNotas.carregar(pasta)
    assert IndiceNotas.carregar(pasta) is primeiro
    (pasta / "nova.md").write_text("# Nova\n\nTexto sobre plantão.\n", encoding="utf-8")
    segundo = IndiceNotas.carregar(pasta)
    assert segundo is not primeiro
    assert segundo.buscar("plantão")[0].fonte == "nova.md"


def test_conjunto_do_rag_aponta_para_documentos_que_existem():
    perguntas = carregar_conjunto(PERGUNTAS_RAG)
    arquivos = {arquivo.name for arquivo in CORPUS_RAG.glob("*.md")}
    assert len(perguntas) == 36
    assert len(arquivos) == 12
    assert {caso["fonte"] for caso in perguntas} <= arquivos
    assert {caso["tipo"] for caso in perguntas} == {"lexical", "parafrase"}
    assert len({caso["id"] for caso in perguntas}) == 36


def test_avaliacao_do_rag_com_tfidf_e_com_embutidor_falso(tmp_path):
    pasta = _corpus(tmp_path)
    perguntas = tmp_path / "perguntas.jsonl"
    perguntas.write_text(
        '{"id": "a", "tipo": "lexical", "fonte": "segredos.md", "pergunta": "Onde fica o cofre?"}\n'
        '{"id": "b", "tipo": "parafrase", "fonte": "segredos.md", "pergunta": "E as senhas?"}\n',
        encoding="utf-8",
    )
    tfidf = avaliar_rag(pasta, perguntas)
    assert tfidf["grupos"]["total"] == {
        "perguntas": 2,
        "top1": 1,
        "top3": 1,
        "soma_rr": 1.0,
        "mrr": 0.5,
    }
    assert tfidf["erros"] == [{"id": "b", "esperado": "segredos.md", "recuperados": []}]
    denso = avaliar_rag(pasta, perguntas, modo="embeddings", embutir=embutidor_falso)
    assert denso["grupos"]["parafrase"]["top1"] == 1
    tabela = tabela_rag([tfidf, denso])
    assert "| tfidf | parafrase | 1 | 0 de 1 | 0 de 1 | 0,00 |" in tabela
    assert "| embeddings | parafrase | 1 | 1 de 1 | 1 de 1 | 1,00 |" in tabela


def test_busca_de_notas_de_exemplo_continua_no_tfidf():
    trechos = buscar_trechos(diretorio_dados() / "notas", "guardrails e autonomia", k=1)
    assert trechos[0].fonte == "guardrails.md"
