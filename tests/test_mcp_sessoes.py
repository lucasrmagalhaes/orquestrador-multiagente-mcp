"""Sessões MCP persistentes: integração real por stdio, sem rede."""

import shutil

import pytest

from orquestrador import mcp_cliente
from orquestrador.caminhos import PACOTE, diretorio_servidores
from orquestrador.constantes import AGENTES, FERRAMENTAS_LEITURA
from orquestrador.mcp_cliente import (
    FerramentaIndisponivel,
    ambiente_do_servidor,
    chamar,
    fechar_sessoes,
    ferramentas_do_servidor,
)


@pytest.fixture(autouse=True)
def _stdio(monkeypatch):
    monkeypatch.setenv("ORQUESTRADOR_MCP", "stdio")


def _sessao(agente):
    return mcp_cliente._gerente._sessoes[agente]


@pytest.mark.parametrize("agente", AGENTES)
def test_servidor_anuncia_exatamente_a_lista_de_leitura_do_agente(agente):
    assert ferramentas_do_servidor(agente) == FERRAMENTAS_LEITURA[agente]


def test_leituras_seguidas_reaproveitam_o_mesmo_servidor():
    primeira = chamar("agenda", "listar_compromissos", {"dia": "2026-11-21"})
    sessao = _sessao("agenda")
    segunda = chamar("agenda", "buscar_compromisso", {"termo": "RAG"})
    assert _sessao("agenda") is sessao
    assert "Daily do time de plataforma" in primeira
    assert "Revisao de RAG" in segunda


def test_mudar_o_diretorio_de_dados_reabre_o_servidor(monkeypatch, tmp_path):
    assert "Daily" in chamar("agenda", "listar_compromissos", {"dia": "2026-11-21"})
    antiga = _sessao("agenda")
    dados = tmp_path / "dados"
    shutil.copytree(PACOTE / "dados_exemplo", dados)
    (dados / "agenda.json").write_text(
        '[{"id": "x", "dia": "2026-11-21", "hora": "07:00", "titulo": "Corrida", "local": "Rua"}]',
        encoding="utf-8",
    )
    monkeypatch.setenv("ORQUESTRADOR_DATA", str(dados))
    assert chamar("agenda", "listar_compromissos", {"dia": "2026-11-21"}) == ("07:00 Corrida (Rua)")
    assert _sessao("agenda") is not antiga
    assert antiga.tarefa.done()


def test_ferramenta_de_outro_servidor_e_recusada_pelo_que_o_servidor_anuncia():
    with pytest.raises(FerramentaIndisponivel, match="não anuncia buscar_notas"):
        chamar("agenda", "buscar_notas", {"consulta": "guardrails"})


def test_sessao_que_cai_e_reaberta_uma_vez():
    chamar("issues", "ler_issue", {"identificador": "AI-22"})
    caida = _sessao("issues")

    class ClienteCaido:
        async def call_tool(self, nome, argumentos):
            raise ConnectionError("pipe fechado")

    caida.cliente = ClienteCaido()
    texto = chamar("issues", "ler_issue", {"identificador": "AI-22"})
    assert "Limite de autonomia" in texto
    assert _sessao("issues") is not caida


def test_servidor_que_nao_inicia_vira_ferramenta_indisponivel(monkeypatch, tmp_path):
    servidores = tmp_path / "mcp_servers"
    servidores.mkdir()
    (servidores / "notas_server.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
    monkeypatch.setenv("ORQUESTRADOR_RAIZ", str(tmp_path))
    with pytest.raises(FerramentaIndisponivel, match="notas"):
        chamar("notas", "listar_notas", {})
    assert "notas" not in mcp_cliente._gerente._sessoes


def test_servidor_lento_estoura_o_tempo_limite(monkeypatch, tmp_path):
    servidores = tmp_path / "mcp_servers"
    servidores.mkdir()
    (servidores / "notas_server.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    monkeypatch.setenv("ORQUESTRADOR_RAIZ", str(tmp_path))
    monkeypatch.setenv("ORQUESTRADOR_MCP_TIMEOUT", "0.5")
    with pytest.raises(FerramentaIndisponivel, match="tempo limite"):
        chamar("notas", "listar_notas", {})
    fechar_sessoes()


def test_tempo_limite_vem_do_ambiente(monkeypatch):
    monkeypatch.delenv("ORQUESTRADOR_MCP_TIMEOUT", raising=False)
    assert mcp_cliente.tempo_limite() == 30.0
    monkeypatch.setenv("ORQUESTRADOR_MCP_TIMEOUT", "abc")
    assert mcp_cliente.tempo_limite() == 30.0
    monkeypatch.setenv("ORQUESTRADOR_MCP_TIMEOUT", "0")
    assert mcp_cliente.tempo_limite() == 0.1


def test_servidor_nao_recebe_chaves_do_orquestrador(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "chave-de-teste")
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "token-de-teste")
    monkeypatch.setenv("ORQUESTRADOR_DATA", "/tmp/dados")
    ambiente = ambiente_do_servidor(diretorio_servidores() / "notas_server.py")
    assert "chave-de-teste" not in ambiente.values()
    assert "token-de-teste" not in ambiente.values()
    assert ambiente["ORQUESTRADOR_DATA"] == "/tmp/dados"
    assert ambiente["PYTHONPATH"].endswith("src")


def test_fechar_duas_vezes_e_reabrir_funciona():
    chamar("notas", "listar_notas", {})
    fechar_sessoes()
    fechar_sessoes()
    assert mcp_cliente._gerente._sessoes == {}
    assert "guardrails.md" in chamar("notas", "listar_notas", {})


def test_agente_sem_servidor_nao_tem_lista():
    with pytest.raises(FerramentaIndisponivel, match="agente sem servidor"):
        ferramentas_do_servidor("financeiro")
