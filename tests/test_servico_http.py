import http.client
import json
import threading

import pytest
from langgraph.checkpoint.memory import MemorySaver

from orquestrador import servico
from orquestrador.servico import LimitadorDeTaxa, PedidoInvalido, Servidor, validar_carga


@pytest.fixture
def subir():
    servidores = []

    def criar(**opcoes):
        servidor = Servidor(("127.0.0.1", 0), **opcoes)
        threading.Thread(
            target=servidor.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        servidores.append(servidor)
        return servidor.server_address[1]

    yield criar
    for servidor in servidores:
        servidor.shutdown()
        servidor.server_close()


def _pedir(porta, metodo, caminho, corpo=None, cabecalhos=None):
    conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=60)
    dados = corpo if isinstance(corpo, bytes | None) else json.dumps(corpo).encode("utf-8")
    conexao.request(metodo, caminho, body=dados, headers=cabecalhos or {})
    resposta = conexao.getresponse()
    carga = json.loads(resposta.read().decode("utf-8"))
    conexao.close()
    return resposta.status, carga, dict(resposta.getheaders())


def test_caminhos_desconhecidos_devolvem_404(subir):
    porta = subir()
    assert _pedir(porta, "GET", "/nada")[0] == 404
    assert _pedir(porta, "POST", "/nada", {})[0] == 404
    assert _pedir(porta, "GET", "/health?x=1")[0] == 200


@pytest.mark.parametrize(
    ("corpo", "status", "erro"),
    [
        (b"{nao e json", 400, "json invalido"),
        (b"\xff\xfe", 400, "json invalido"),
        ([1, 2, 3], 400, "o corpo precisa ser um objeto json"),
        ({}, 400, "pergunta vazia"),
        ({"pergunta": "   "}, 400, "pergunta vazia"),
        ({"pergunta": 42}, 400, "pergunta precisa ser texto"),
        ({"pergunta": "oi", "retomar": "sim"}, 400, "retomar precisa ser booleano"),
        ({"pergunta": "oi", "thread_id": "a b"}, 400, "thread_id invalido"),
        ({"pergunta": "oi", "thread_id": 7}, 400, "thread_id invalido"),
        ({"retomar": True}, 400, "retomar exige thread_id"),
        ({"pergunta": "x" * 2001}, 413, "pergunta acima de 2000 caracteres"),
    ],
)
def test_entrada_invalida_e_recusada_com_status_claro(subir, corpo, status, erro):
    porta = subir()
    recebido, carga, _ = _pedir(porta, "POST", "/perguntar", corpo)
    assert (recebido, carga["erro"]) == (status, erro)


def test_corpo_grande_e_recusado_sem_ser_lido(subir):
    porta = subir()
    conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=60)
    conexao.putrequest("POST", "/perguntar")
    conexao.putheader("Content-Length", str(50 * 1024 * 1024))
    conexao.endheaders()
    resposta = conexao.getresponse()
    assert resposta.status == 413
    assert "corpo acima de" in json.loads(resposta.read())["erro"]
    conexao.close()


def test_content_length_invalido(subir):
    porta = subir()
    status, carga, _ = _pedir(porta, "POST", "/perguntar", b"", {"Content-Length": "abc"})
    assert (status, carga["erro"]) == (400, "content-length invalido")


def test_limite_de_requisicoes_por_cliente(subir):
    porta = subir(limitador=LimitadorDeTaxa(2))
    pedido = {"pergunta": "Quais compromissos tenho em 2026-11-21?"}
    assert _pedir(porta, "POST", "/perguntar", pedido)[0] == 200
    assert _pedir(porta, "POST", "/perguntar", pedido)[0] == 200
    status, carga, cabecalhos = _pedir(porta, "POST", "/perguntar", pedido)
    assert status == 429
    assert carga["erro"] == "muitas requisicoes"
    assert cabecalhos["Retry-After"] == "60"
    # O health não entra na conta.
    assert _pedir(porta, "GET", "/health")[0] == 200


def test_limitador_libera_depois_da_janela_e_zero_desliga():
    agora = [0.0]
    limitador = LimitadorDeTaxa(1, relogio=lambda: agora[0])
    assert limitador.permitir("a")
    assert not limitador.permitir("a")
    assert limitador.permitir("b")
    agora[0] = 60.0
    assert limitador.permitir("a")
    assert all(LimitadorDeTaxa(0).permitir("a") for _ in range(100))


def test_limite_por_minuto_vem_do_ambiente(monkeypatch):
    monkeypatch.delenv("ORQUESTRADOR_LIMITE_POR_MINUTO", raising=False)
    assert servico.limite_por_minuto() == 60
    monkeypatch.setenv("ORQUESTRADOR_LIMITE_POR_MINUTO", "5")
    assert servico.limite_por_minuto() == 5
    monkeypatch.setenv("ORQUESTRADOR_LIMITE_POR_MINUTO", "-3")
    assert servico.limite_por_minuto() == 0
    monkeypatch.setenv("ORQUESTRADOR_LIMITE_POR_MINUTO", "muito")
    assert servico.limite_por_minuto() == 60


def test_validar_carga_gera_thread_id_quando_falta():
    pergunta, thread_id, retomar = validar_carga({"pergunta": "oi"})
    assert (pergunta, retomar) == ("oi", False)
    assert len(thread_id) == 36
    with pytest.raises(PedidoInvalido) as erro:
        validar_carga("texto solto")
    assert erro.value.status == 400


def test_falha_no_meio_devolve_409_e_a_retomada_conclui_com_sqlite(subir, monkeypatch, tmp_path):
    monkeypatch.setenv("ORQUESTRADOR_CHECKPOINT", str(tmp_path / "ckpt.sqlite"))
    porta = subir()
    monkeypatch.setenv("ORQUESTRADOR_FALHA_NO", "notas")
    pedido = {
        "pergunta": "Quais compromissos tenho em 2026-11-21 e o que as notas dizem sobre RAG?",
        "thread_id": "conversa-1",
    }
    status, carga, _ = _pedir(porta, "POST", "/perguntar", pedido)
    assert status == 409
    assert carga["retomavel"] is True
    assert carga["thread_id"] == "conversa-1"

    monkeypatch.delenv("ORQUESTRADOR_FALHA_NO")
    status, carga, _ = _pedir(
        porta, "POST", "/perguntar", {"retomar": True, "thread_id": "conversa-1"}
    )
    assert status == 200
    assert carga["agentes"] == ["agenda", "notas"]
    assert (tmp_path / "ckpt.sqlite").exists()


def test_provedor_sem_chave_devolve_503(subir, monkeypatch):
    porta = subir()
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    status, carga, _ = _pedir(porta, "POST", "/perguntar", {"pergunta": "Quais notas existem?"})
    assert status == 503
    assert "OPENAI_API_KEY" in carga["erro"]


def test_erro_do_provedor_devolve_502_e_erro_interno_nao_vaza_detalhe(subir, monkeypatch):
    porta = subir()

    def provedor_fora(*args, **kwargs):
        raise servico.ProvedorErro("HTTP 500: fora do ar")

    monkeypatch.setattr(servico, "executar", provedor_fora)
    status, carga, _ = _pedir(porta, "POST", "/perguntar", {"pergunta": "oi"})
    assert (status, carga["erro"]) == (502, "HTTP 500: fora do ar")

    def quebrado(*args, **kwargs):
        raise RuntimeError("caminho interno /srv/segredo")

    monkeypatch.setattr(servico, "executar", quebrado)
    status, carga, _ = _pedir(porta, "POST", "/perguntar", {"pergunta": "oi"})
    assert status == 500
    assert carga["erro"] == "erro interno"
    assert "segredo" not in json.dumps(carga)


def test_servir_usa_a_porta_do_ambiente(monkeypatch):
    criados = []

    class ServidorFalso:
        def __init__(self, endereco):
            criados.append(endereco)

        def serve_forever(self):
            criados.append("servindo")

    monkeypatch.setattr(servico, "Servidor", ServidorFalso)
    monkeypatch.setenv("PORT", "9191")
    servico.servir()
    assert criados == [("127.0.0.1", 9191), "servindo"]


def test_retomar_sem_pedido_interrompido_devolve_404(subir):
    porta = subir()
    corpo = {"retomar": True, "thread_id": "nunca-existiu"}
    status, carga, _ = _pedir(porta, "POST", "/perguntar", corpo)
    assert status == 404
    assert "nenhum pedido interrompido" in carga["erro"]


def test_pedido_concluido_sai_do_checkpoint_e_nao_pode_ser_relido(subir):
    checkpointer = MemorySaver()
    porta = subir(checkpointer=checkpointer)
    pedido = {"pergunta": "Quais compromissos tenho em 2026-11-21?", "thread_id": "conversa-2"}
    assert _pedir(porta, "POST", "/perguntar", pedido)[0] == 200
    assert not checkpointer.storage
    retomada = {"retomar": True, "thread_id": "conversa-2"}
    assert _pedir(porta, "POST", "/perguntar", retomada)[0] == 404


def test_token_e_exigido_quando_configurado(subir, monkeypatch):
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "token-de-teste")
    porta = subir()
    pedido = {"pergunta": "Quais compromissos tenho em 2026-11-21?"}
    status, carga, cabecalhos = _pedir(porta, "POST", "/perguntar", pedido)
    assert (status, carga["erro"]) == (401, "token ausente ou invalido")
    assert cabecalhos["WWW-Authenticate"] == "Bearer"
    errado = {"Authorization": "Bearer outro-token"}
    assert _pedir(porta, "POST", "/perguntar", pedido, errado)[0] == 401
    certo = {"Authorization": "Bearer token-de-teste"}
    assert _pedir(porta, "POST", "/perguntar", pedido, certo)[0] == 200
    # O health continua aberto para a sonda do orquestrador de contêineres.
    assert _pedir(porta, "GET", "/health")[0] == 200
