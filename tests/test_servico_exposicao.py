"""Quem alcança o serviço HTTP, o que o derruba e o que ele conta para fora."""

import http.client
import io
import json
import socket
import threading
import time
import urllib.error

import pytest

from orquestrador import servico
from orquestrador.cli import main
from orquestrador.servico import Servidor

PEDIDO = {"pergunta": "Quais compromissos tenho em 2026-11-21?"}


@pytest.fixture
def subir():
    servidores = []

    def criar():
        servidor = Servidor(("127.0.0.1", 0))
        threading.Thread(
            target=servidor.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        servidores.append(servidor)
        return servidor.server_address[1]

    yield criar
    for servidor in servidores:
        servidor.shutdown()
        servidor.server_close()


def _perguntar(porta, corpo=PEDIDO, **cabecalhos):
    dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode("utf-8")
    conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=30)
    try:
        conexao.request("POST", "/perguntar", body=dados, headers=cabecalhos)
        resposta = conexao.getresponse()
        return resposta.status, json.loads(resposta.read())
    finally:
        conexao.close()


@pytest.fixture
def enderecos(monkeypatch):
    """Troca o servidor por um que só anota o endereço: nenhum teste abre porta para a rede."""
    usados = []

    def iniciar(self, endereco, tratador):
        usados.append(endereco)

    monkeypatch.setattr(servico.ThreadingHTTPServer, "__init__", iniciar)
    monkeypatch.setattr(Servidor, "serve_forever", lambda self: None)
    monkeypatch.delenv("PORT", raising=False)
    return usados


@pytest.mark.parametrize("host", [None, "", "127.0.0.1", "127.0.0.2", "localhost"])
def test_sem_token_o_servico_so_escuta_na_propria_maquina(enderecos, monkeypatch, host):
    if host is not None:
        monkeypatch.setenv("ORQUESTRADOR_HOST", host)
    servico.servir()
    assert enderecos == [(host or "127.0.0.1", 8080)]


@pytest.mark.parametrize("token", ["", "   "])
@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.0.10", "::", "minha-maquina"])
def test_abrir_para_a_rede_sem_token_impede_o_inicio(enderecos, monkeypatch, capsys, host, token):
    monkeypatch.setenv("ORQUESTRADOR_HOST", host)
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", token)
    assert main(["servir"]) == 2
    erro = capsys.readouterr().err
    assert host in erro
    assert "ORQUESTRADOR_TOKEN" in erro
    assert enderecos == []


def test_servidor_criado_direto_tambem_recusa_host_vazio_sem_token(enderecos):
    # Para o socket, host vazio quer dizer todas as interfaces.
    with pytest.raises(servico.ServicoAberto):
        Servidor(("", 0))
    assert enderecos == []


def test_abrir_para_a_rede_com_token_funciona(enderecos, monkeypatch):
    monkeypatch.setenv("ORQUESTRADOR_HOST", "0.0.0.0")
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "a" * 16)
    assert main(["servir"]) == 0
    assert enderecos == [("0.0.0.0", 8080)]


def test_senha_curta_nao_abre_para_a_rede(enderecos, monkeypatch, capsys):
    monkeypatch.setenv("ORQUESTRADOR_HOST", "0.0.0.0")
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "senha-de-teste1")
    assert main(["servir"]) == 2
    erro = capsys.readouterr().err
    assert "16 caracteres" in erro
    assert "senha-de-teste1" not in erro
    assert enderecos == []
    # Na própria máquina a senha é opcional, e uma curta não atrapalha.
    monkeypatch.setenv("ORQUESTRADOR_HOST", "127.0.0.1")
    assert main(["servir"]) == 0


@pytest.mark.parametrize("codificacao", ["utf-8", "latin-1"])
def test_token_com_acento_e_aceito(subir, monkeypatch, codificacao):
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "sol-de-verão")
    porta = subir()
    assert _perguntar(porta, Authorization="Bearer sol-de-verão".encode(codificacao))[0] == 200
    assert _perguntar(porta, Authorization="Bearer sol-de-verao")[0] == 401


@pytest.mark.parametrize(
    "cabecalhos",
    [
        {"Host": "atacante.example"},
        {"Host": "127.0.0.1.atacante.example:8080"},
        {"Origin": "https://atacante.example"},
        {"Origin": "null"},
    ],
)
def test_sem_token_um_site_aberto_no_navegador_nao_usa_o_servico(subir, cabecalhos):
    porta = subir()
    status, carga = _perguntar(porta, **cabecalhos)
    assert status == 403
    assert "ORQUESTRADOR_TOKEN" in carga["erro"]


@pytest.mark.parametrize(
    "cabecalhos",
    [
        {"Host": "localhost:8080"},
        {"Host": "[::1]:8080"},
        {"Origin": "http://localhost:3000"},
    ],
)
def test_sem_token_o_uso_local_continua(subir, cabecalhos):
    assert _perguntar(subir(), **cabecalhos)[0] == 200


def test_com_token_o_host_publico_e_aceito(subir, monkeypatch):
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "token-de-teste")
    porta = subir()
    cabecalhos = {"Host": "app.example", "Authorization": "Bearer token-de-teste"}
    assert _perguntar(porta, **cabecalhos)[0] == 200


@pytest.mark.parametrize(
    "corpo",
    [b"[" * 16_000, b'{"pergunta": ' + b"1" * 5_000 + b"}"],
    ids=["aninhado", "numero-gigante"],
)
def test_json_que_estoura_o_leitor_responde_400(subir, corpo):
    assert _perguntar(subir(), corpo) == (400, {"erro": "json invalido"})


def test_cliente_que_nao_termina_o_corpo_e_dispensado(subir, monkeypatch):
    assert servico.Tratador.timeout == servico.ESPERA_CLIENTE
    monkeypatch.setattr(servico.Tratador, "timeout", 0.2)
    with socket.create_connection(("127.0.0.1", subir()), timeout=5) as conexao:
        conexao.sendall(
            b"POST /perguntar HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100\r\n\r\n{"
        )
        recebido = conexao.recv(4096)
    assert b" 408 " in recebido.split(b"\r\n", 1)[0]


def test_corpo_do_erro_do_provedor_fica_no_log(subir, monkeypatch, caplog):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "chave-falsa")
    porta = subir()

    def recusa(pedido, timeout=0):
        corpo = io.BytesIO(b'{"error": "Incorrect API key provided: chave-fa***lsa, org-interna"}')
        raise urllib.error.HTTPError(pedido.full_url, 401, "Unauthorized", None, corpo)

    monkeypatch.setattr("urllib.request.urlopen", recusa)
    monkeypatch.setattr(servico.logger, "propagate", True)
    status, carga = _perguntar(porta)
    assert (status, carga["erro"]) == (502, "HTTP 401 do provedor")
    assert "org-interna" not in json.dumps(carga)
    assert "org-interna" in caplog.text


def _gotejar(porta, inicio, byte):
    """Cliente lento de verdade: um byte a cada 50 ms. Devolve a resposta e quanto durou."""
    parar = threading.Event()
    comeco = time.monotonic()
    with socket.create_connection(("127.0.0.1", porta), timeout=5) as conexao:
        conexao.sendall(inicio)

        def enviar():
            while not parar.wait(0.05):
                try:
                    conexao.sendall(byte)
                except OSError:
                    return

        gotas = threading.Thread(target=enviar, daemon=True)
        gotas.start()
        try:
            recebido = conexao.recv(4096)
        except ConnectionResetError:
            recebido = b""
        finally:
            parar.set()
            gotas.join()
    return recebido, time.monotonic() - comeco


@pytest.mark.parametrize(
    ("inicio", "byte", "esperado"),
    [
        (
            b"POST /perguntar HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 9000\r\n\r\n",
            b" ",
            b"HTTP/1.0 408 ",
        ),
        (b"GET /health HTTP/1.1\r\nX-Lento: ", b"a", b""),
    ],
    ids=["corpo", "cabecalho"],
)
def test_cliente_que_goteja_esbarra_no_prazo_total(subir, monkeypatch, inicio, byte, esperado):
    # Cada byte chega dentro do prazo por leitura, que sozinho nunca venceria.
    monkeypatch.setattr(servico, "PRAZO_RECEBER", 0.5, raising=False)
    recebido, duracao = _gotejar(subir(), inicio, byte)
    assert recebido.startswith(esperado)
    assert bool(recebido) == bool(esperado)
    assert 0.4 < duracao < 3


def test_conexoes_acima_do_teto_recebem_503_e_a_vaga_volta(subir, monkeypatch):
    monkeypatch.setattr(servico, "MAX_CONEXOES", 2, raising=False)
    porta = subir()
    paradas = [socket.create_connection(("127.0.0.1", porta), timeout=5) for _ in range(2)]
    try:
        conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
        conexao.request("POST", "/perguntar", body=json.dumps(PEDIDO))
        resposta = conexao.getresponse()
        assert resposta.status == 503
        assert int(resposta.headers["Retry-After"]) > 0
        assert json.loads(resposta.read()) == {"erro": "muitas conexoes abertas"}
        conexao.close()
    finally:
        for parada in paradas:
            parada.close()
    limite = time.monotonic() + 5
    while (status := _perguntar(porta)[0]) == 503 and time.monotonic() < limite:
        time.sleep(0.02)
    assert status == 200


def test_pedido_que_espera_demais_na_fila_recebe_503(subir, monkeypatch):
    monkeypatch.setattr(servico, "ESPERA_FILA", 0.2, raising=False)
    porta = subir()
    executar = servico.executar
    comecou, liberar = threading.Event(), threading.Event()

    def provedor_lento(*args, **kwargs):
        comecou.set()
        liberar.wait(5)
        return executar(*args, **kwargs)

    monkeypatch.setattr(servico, "executar", provedor_lento)
    primeiro = []
    lento = threading.Thread(target=lambda: primeiro.append(_perguntar(porta)[0]))
    lento.start()
    try:
        assert comecou.wait(5)
        conexao = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
        conexao.request("POST", "/perguntar", body=json.dumps(PEDIDO))
        resposta = conexao.getresponse()
        assert resposta.status == 503
        assert int(resposta.headers["Retry-After"]) > 0
        assert json.loads(resposta.read()) == {"erro": "servico ocupado"}
        conexao.close()
    finally:
        liberar.set()
        lento.join()
    # Quem já estava sendo atendido termina, e a fila anda de novo.
    assert primeiro == [200]
    assert _perguntar(porta)[0] == 200
