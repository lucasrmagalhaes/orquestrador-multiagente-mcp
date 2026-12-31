"""Quem alcança o serviço HTTP, o que o derruba e o que ele conta para fora."""

import http.client
import io
import json
import socket
import threading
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
    monkeypatch.setenv("ORQUESTRADOR_TOKEN", "token-de-teste")
    assert main(["servir"]) == 0
    assert enderecos == [("0.0.0.0", 8080)]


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
