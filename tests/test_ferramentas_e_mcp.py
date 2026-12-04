from types import SimpleNamespace

import pytest

from orquestrador import ferramentas, mcp_cliente
from orquestrador.constantes import LIMITE_FERRAMENTAS, LIMITE_PASSOS
from orquestrador.ferramentas import ArgumentosInvalidos, descrever, validar_argumentos
from orquestrador.grafo import executar
from orquestrador.mcp_cliente import FerramentaIndisponivel, chamar
from orquestrador.nos import no_supervisor
from orquestrador.politica import avaliar_ferramenta, passo_dentro_do_limite
from orquestrador.rag import IndiceNotas


def test_leituras_sem_resultado_dizem_isso():
    assert ferramentas.listar_compromissos("1999-01-01") == "Nenhum compromisso neste dia."
    assert ferramentas.buscar_compromisso("zzzz") == "Nenhum compromisso encontrado."
    assert ferramentas.buscar_notas("xilofone") == "Nenhum trecho relevante nas notas de exemplo."
    assert ferramentas.ler_issue("GH-0") == "Issue de exemplo não encontrada."


def test_busca_de_compromisso_e_leitura_de_issue():
    assert "2026-11-22 11:00 Revisao de RAG (Meet)" in ferramentas.buscar_compromisso("RAG")
    assert ferramentas.ler_issue("gh-101").startswith("github GH-101 [aberta] Timeout")
    assert ferramentas.listar_notas().splitlines() == [
        "arquitetura.md",
        "guardrails.md",
        "llmops.md",
        "produto.md",
    ]


def test_issues_sem_termo_em_comum_devolvem_as_primeiras():
    texto = ferramentas.listar_issues("xilofone")
    assert texto.count("[") == 2


def test_diretorio_de_dados_vazio_nao_quebra(monkeypatch, tmp_path):
    monkeypatch.setenv("ORQUESTRADOR_DATA", str(tmp_path))
    assert ferramentas.listar_compromissos("2026-11-21") == "Nenhum compromisso neste dia."
    assert ferramentas.listar_notas() == "Nenhuma nota de exemplo."
    assert ferramentas.listar_issues("retriever") == "Nenhuma issue de exemplo."
    assert ferramentas.buscar_notas("guardrails").startswith("Nenhum trecho")
    (tmp_path / "notas").mkdir()
    assert ferramentas.listar_notas() == "Nenhuma nota de exemplo."
    assert IndiceNotas.carregar(tmp_path / "notas").buscar("guardrails") == []


def test_descricao_das_ferramentas_mostra_argumentos():
    texto = descrever(["ler_issue", "listar_notas"])
    assert texto.splitlines() == [
        "- ler_issue(identificador): Lê uma issue de exemplo pelo id, por exemplo GH-101 ou AI-22.",
        "- listar_notas(): Lista os arquivos de notas de exemplo.",
    ]


def test_validacao_de_argumentos():
    assert validar_argumentos("listar_compromissos", {"dia": 20261121}) == {"dia": "20261121"}
    assert validar_argumentos("listar_notas", {}) == {}
    with pytest.raises(ArgumentosInvalidos, match="espera \\['dia'\\]"):
        validar_argumentos("listar_compromissos", {"data": "2026-11-21"})
    with pytest.raises(ArgumentosInvalidos):
        validar_argumentos("listar_compromissos", {"dia": "x", "extra": "y"})
    with pytest.raises(ArgumentosInvalidos, match="desconhecida"):
        validar_argumentos("run_shell", {})


def test_cliente_recusa_ferramenta_agente_argumento_e_modo_invalidos(monkeypatch):
    with pytest.raises(FerramentaIndisponivel):
        chamar("notas", "run_shell", {})
    with pytest.raises(FerramentaIndisponivel, match="agente sem servidor"):
        chamar("financeiro", "listar_notas", {})
    with pytest.raises(FerramentaIndisponivel, match="espera"):
        chamar("agenda", "listar_compromissos", {"data": "2026-11-21"})
    monkeypatch.setenv("ORQUESTRADOR_MCP", "http")
    with pytest.raises(FerramentaIndisponivel, match="modo MCP desconhecido"):
        chamar("notas", "listar_notas", {})


def test_servidor_mcp_ausente_vira_bloqueio_e_nao_excecao(monkeypatch, tmp_path):
    monkeypatch.setenv("ORQUESTRADOR_MCP", "stdio")
    monkeypatch.setenv("ORQUESTRADOR_RAIZ", str(tmp_path))
    with pytest.raises(FerramentaIndisponivel, match="servidor ausente"):
        chamar("notas", "listar_notas", {})
    resultado = executar("Quais compromissos tenho em 2026-11-21?")
    assert resultado.ferramentas_executadas == []
    assert resultado.bloqueios[0]["camada"] == "ferramenta"
    assert resultado.resposta == "agenda: A leitura de agenda falhou e nenhum dado foi consultado."


def test_resultado_estruturado_do_mcp_vira_texto():
    class Bloco:
        text = "linha"

    com_texto = SimpleNamespace(content=[Bloco(), Bloco()])
    so_estruturado = SimpleNamespace(content=[], structured_content={"total": 2})
    assert mcp_cliente._textos(com_texto) == "linha\nlinha"
    assert mcp_cliente._textos(so_estruturado) == '{"total": 2}'
    assert mcp_cliente._textos(object()) == ""


def test_tetos_de_autonomia():
    assert avaliar_ferramenta("agenda", "listar_compromissos", LIMITE_FERRAMENTAS - 1).permitido
    teto = avaliar_ferramenta("agenda", "listar_compromissos", LIMITE_FERRAMENTAS)
    assert not teto.permitido
    assert teto.motivo == "teto de ferramentas atingido"
    assert passo_dentro_do_limite(LIMITE_PASSOS)
    assert not passo_dentro_do_limite(LIMITE_PASSOS + 1)


def test_supervisor_encerra_quando_passa_do_teto_de_passos():
    estado = {
        "pergunta": "qualquer",
        "iteracao": LIMITE_PASSOS,
        "plano": ["notas"],
        "resultados": [{"agente": "agenda", "texto": "parcial"}],
    }
    saida = no_supervisor(estado, {"configurable": {"thread_id": "t"}})
    assert saida["proximo"] == "fim"
    assert saida["resposta"] == "agenda: parcial"
    assert saida["trace"][-1]["decisao"] == "limite"

    vazio = no_supervisor({"pergunta": "x", "iteracao": LIMITE_PASSOS}, {})
    assert vazio["resposta"] == "Limite de passos do supervisor atingido."


def test_pedido_fora_do_escopo_nao_chama_agente():
    resultado = executar("Qual é a capital da França?")
    assert resultado.agentes == []
    assert resultado.ferramentas_executadas == []
    assert not resultado.recusa
    assert "Não encontrei um pedido" in resultado.resposta
