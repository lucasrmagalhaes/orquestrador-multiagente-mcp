"""HTTP mínimo para o contêiner e para Cloud Run ou ECS."""

from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from orquestrador.grafo import NadaParaRetomar, executar
from orquestrador.guardrails import preparar_detector
from orquestrador.llm import ChaveAusente, ProvedorErro, provedor_atual
from orquestrador.nos import FalhaControlada
from orquestrador.tracing import logger

LIMITE_CORPO_BYTES = 16 * 1024
LIMITE_PERGUNTA = 2000
_THREAD_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_MAX_CLIENTES = 10_000


class PedidoInvalido(ValueError):
    """Erro de entrada com o status HTTP que deve voltar ao cliente."""

    def __init__(self, status: int, mensagem: str) -> None:
        super().__init__(mensagem)
        self.status = status


class LimitadorDeTaxa:
    """Janela deslizante de 60 segundos por cliente, em memória. Zero desliga."""

    def __init__(self, por_minuto: int, relogio: Callable[[], float] = time.monotonic) -> None:
        self.por_minuto = por_minuto
        self._relogio = relogio
        self._janelas: dict[str, deque[float]] = {}
        self._trava = threading.Lock()

    def permitir(self, cliente: str) -> bool:
        if self.por_minuto <= 0:
            return True
        agora = self._relogio()
        with self._trava:
            if cliente not in self._janelas and len(self._janelas) >= _MAX_CLIENTES:
                self._janelas.clear()
            janela = self._janelas.setdefault(cliente, deque())
            while janela and agora - janela[0] >= 60:
                janela.popleft()
            if len(janela) >= self.por_minuto:
                return False
            janela.append(agora)
            return True


def limite_por_minuto() -> int:
    bruto = os.environ.get("ORQUESTRADOR_LIMITE_POR_MINUTO", "60").strip()
    try:
        return max(int(bruto), 0)
    except ValueError:
        return 60


def token_de_acesso() -> str:
    """Token exigido em /perguntar. Vazio deixa o serviço aberto, como na demonstração."""
    return os.environ.get("ORQUESTRADOR_TOKEN", "").strip()


def criar_checkpointer() -> BaseCheckpointSaver[Any]:
    caminho = os.environ.get("ORQUESTRADOR_CHECKPOINT", "").strip()
    if not caminho:
        return MemorySaver()
    conexao = sqlite3.connect(caminho, check_same_thread=False)
    return SqliteSaver(conexao)


def validar_carga(carga: object) -> tuple[str, str, bool]:
    """Devolve pergunta, thread_id e se é retomada. Levanta PedidoInvalido com o status."""
    if not isinstance(carga, dict):
        raise PedidoInvalido(400, "o corpo precisa ser um objeto json")
    retomar = carga.get("retomar", False)
    if not isinstance(retomar, bool):
        raise PedidoInvalido(400, "retomar precisa ser booleano")
    pergunta = carga.get("pergunta", "")
    if not isinstance(pergunta, str):
        raise PedidoInvalido(400, "pergunta precisa ser texto")
    if len(pergunta) > LIMITE_PERGUNTA:
        raise PedidoInvalido(413, f"pergunta acima de {LIMITE_PERGUNTA} caracteres")
    thread_id = carga.get("thread_id")
    if thread_id is None:
        if retomar:
            raise PedidoInvalido(400, "retomar exige thread_id")
        thread_id = str(uuid.uuid4())
    elif not isinstance(thread_id, str) or not _THREAD_ID.fullmatch(thread_id):
        raise PedidoInvalido(400, "thread_id invalido")
    if not retomar and not pergunta.strip():
        raise PedidoInvalido(400, "pergunta vazia")
    return pergunta, thread_id, retomar


class Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        endereco: tuple[str, int],
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        limitador: LimitadorDeTaxa | None = None,
    ) -> None:
        super().__init__(endereco, Tratador)
        self.checkpointer = checkpointer if checkpointer is not None else criar_checkpointer()
        self.limitador = limitador or LimitadorDeTaxa(limite_por_minuto())
        self.token = token_de_acesso()
        # O grafo roda um pedido por vez: a conexão SQLite do checkpoint é uma só.
        self.trava = threading.Lock()


class Tratador(BaseHTTPRequestHandler):
    server: Servidor

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/health":
            self._json(200, {"status": "ok", "provedor": provedor_atual()})
            return
        self._json(404, {"erro": "caminho nao encontrado"})

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] != "/perguntar":
            self._json(404, {"erro": "caminho nao encontrado"})
            return
        if not self.server.limitador.permitir(self.client_address[0]):
            self.close_connection = True
            self._json(429, {"erro": "muitas requisicoes"}, {"Retry-After": "60"})
            return
        if not self._autorizado():
            self.close_connection = True
            self._json(401, {"erro": "token ausente ou invalido"}, {"WWW-Authenticate": "Bearer"})
            return
        try:
            pergunta, thread_id, retomar = validar_carga(self._ler_corpo())
        except PedidoInvalido as exc:
            self._json(exc.status, {"erro": str(exc)})
            return
        try:
            with self.server.trava:
                resultado = executar(
                    None if retomar else pergunta,
                    thread_id=thread_id,
                    checkpointer=self.server.checkpointer,
                    retomar=retomar,
                )
                # Pedido concluído não precisa de checkpoint. Sem isso a memória só cresce
                # e quem soubesse o thread_id poderia reler a resposta.
                self.server.checkpointer.delete_thread(thread_id)
        except FalhaControlada as exc:
            self._json(409, {"erro": str(exc), "thread_id": thread_id, "retomavel": True})
            return
        except NadaParaRetomar as exc:
            self._json(404, {"erro": str(exc)})
            return
        except ChaveAusente as exc:
            self._json(503, {"erro": str(exc)})
            return
        except ProvedorErro as exc:
            self._json(502, {"erro": str(exc)})
            return
        except Exception:
            # O detalhe fica no log do servidor e não vai para o cliente.
            logger.exception("erro interno em /perguntar")
            self._json(500, {"erro": "erro interno", "thread_id": thread_id})
            return
        self._json(
            200,
            {
                "resposta": resultado.resposta,
                "agentes": resultado.agentes,
                "recusa": resultado.recusa,
                "thread_id": resultado.thread_id,
                "ferramentas_executadas": resultado.ferramentas_executadas,
                "ferramentas_recusadas": resultado.ferramentas_recusadas,
                "bloqueios": resultado.bloqueios,
                "trace": resultado.trace,
            },
        )

    def _autorizado(self) -> bool:
        if not self.server.token:
            return True
        recebido = self.headers.get("Authorization", "")
        esperado = f"Bearer {self.server.token}"
        return hmac.compare_digest(recebido.encode("utf-8"), esperado.encode("utf-8"))

    def _ler_corpo(self) -> object:
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            tamanho = -1
        if tamanho < 0:
            self.close_connection = True
            raise PedidoInvalido(400, "content-length invalido")
        if tamanho > LIMITE_CORPO_BYTES:
            # O corpo não é lido. A conexão fecha para o resto não virar outro pedido.
            self.close_connection = True
            raise PedidoInvalido(413, f"corpo acima de {LIMITE_CORPO_BYTES} bytes")
        try:
            return json.loads(self.rfile.read(tamanho).decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PedidoInvalido(400, "json invalido") from exc

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _json(
        self, status: int, carga: dict[str, Any], cabecalhos: dict[str, str] | None = None
    ) -> None:
        corpo = json.dumps(carga, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        for nome, valor in (cabecalhos or {}).items():
            self.send_header(nome, valor)
        self.end_headers()
        self.wfile.write(corpo)


def servir(host: str = "0.0.0.0", porta: int | None = None) -> None:
    preparar_detector()
    escolhida = porta if porta is not None else int(os.environ.get("PORT", "8080"))
    httpd = Servidor((host, escolhida))
    httpd.serve_forever()
