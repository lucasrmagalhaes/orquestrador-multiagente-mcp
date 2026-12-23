import os

import pytest


@pytest.fixture(autouse=True)
def _ambiente_de_teste(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("ORQUESTRADOR_MCP", "processo")
    # Folga para máquinas de CI lentas: subir um servidor MCP pode levar vários segundos.
    monkeypatch.setenv("ORQUESTRADOR_MCP_TIMEOUT", "120")
    # Os testes rodam sem rede. Os do classificador real pedem a fixture abaixo.
    monkeypatch.setenv("ORQUESTRADOR_DETECTOR", "regex")
    monkeypatch.delenv("ORQUESTRADOR_RETRIEVER", raising=False)
    monkeypatch.delenv("ORQUESTRADOR_TOKEN", raising=False)
    monkeypatch.delenv("ORQUESTRADOR_FALHA_NO", raising=False)
    monkeypatch.delenv("ORQUESTRADOR_DATA", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


@pytest.fixture
def classificador_real(_ambiente_de_teste, monkeypatch):
    """O detector padrão, com o modelo de verdade. Sem o modelo, pula, menos no CI."""
    from orquestrador.classificador import ClassificadorIndisponivel
    from orquestrador.guardrails import preparar_detector

    monkeypatch.delenv("ORQUESTRADOR_DETECTOR")
    try:
        preparar_detector()
    except ClassificadorIndisponivel as exc:
        if os.environ.get("ORQUESTRADOR_EXIGIR_CLASSIFICADOR") == "1":
            raise
        pytest.skip(str(exc))


@pytest.fixture(autouse=True, scope="session")
def _encerra_servidores_mcp():
    yield
    from orquestrador.mcp_cliente import fechar_sessoes

    fechar_sessoes()
