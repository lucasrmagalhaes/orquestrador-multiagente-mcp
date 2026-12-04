import json
import logging
import sys
import types

import pytest

from orquestrador import tracing


@pytest.fixture(autouse=True)
def _estado_limpo(monkeypatch):
    monkeypatch.setattr(tracing, "_langfuse", None)
    monkeypatch.setattr(tracing, "_langfuse_estado", "pendente")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)


@pytest.fixture
def linhas(monkeypatch):
    registros = []

    class Coletor(logging.Handler):
        def emit(self, record):
            registros.append(json.loads(record.getMessage()))

    coletor = Coletor()
    tracing.logger.addHandler(coletor)
    yield registros
    tracing.logger.removeHandler(coletor)


def _com_chaves(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-teste")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "chave-de-teste")


def test_evento_sai_como_json_com_etapa_e_horario(linhas):
    evento = tracing.emitir("supervisor", thread_id="t1", decisao="delegar")
    assert evento["etapa"] == "supervisor"
    assert evento["ts"].endswith("+00:00")
    assert linhas == [evento]
    assert tracing._langfuse_estado == "desligado"


def test_chaves_sem_o_pacote_nao_derrubam_o_pedido(monkeypatch, linhas):
    _com_chaves(monkeypatch)
    monkeypatch.setitem(sys.modules, "langfuse", None)
    tracing.emitir("agenda")
    assert tracing._langfuse_estado == "pacote_ausente"
    assert [linha["etapa"] for linha in linhas] == ["agenda", "langfuse"]
    assert linhas[1]["detalhe"] == "chaves presentes e pacote ausente"


def _modulo_falso(cliente):
    modulo = types.ModuleType("langfuse")
    modulo.Langfuse = cliente
    return modulo


def test_com_cliente_o_evento_tambem_vai_para_o_langfuse(monkeypatch):
    _com_chaves(monkeypatch)
    enviados = []

    class Cliente:
        def trace(self, name, metadata):
            enviados.append((name, metadata["etapa"]))

    monkeypatch.setitem(sys.modules, "langfuse", _modulo_falso(Cliente))
    tracing.emitir("notas")
    tracing.emitir("issues")
    assert enviados == [("notas", "notas"), ("issues", "issues")]
    assert tracing._langfuse_estado == "ativo"


def test_cliente_que_nao_inicia_ou_falha_no_envio_e_desligado(monkeypatch, linhas):
    _com_chaves(monkeypatch)

    def nao_inicia():
        raise RuntimeError("host inválido")

    monkeypatch.setitem(sys.modules, "langfuse", _modulo_falso(nao_inicia))
    tracing.emitir("agenda")
    assert tracing._langfuse_estado == "falhou"
    assert "cliente nao iniciou: host inválido" in linhas[1]["detalhe"]

    class FalhaNoEnvio:
        def trace(self, name, metadata):
            raise ConnectionError("fora do ar")

    monkeypatch.setattr(tracing, "_langfuse_estado", "pendente")
    monkeypatch.setitem(sys.modules, "langfuse", _modulo_falso(FalhaNoEnvio))
    evento = tracing.emitir("notas")
    assert evento["etapa"] == "notas"
    assert tracing._langfuse_estado == "falhou"
