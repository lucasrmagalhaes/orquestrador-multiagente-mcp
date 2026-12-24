"""Cliente das ferramentas.

No modo `stdio`, cada agente fala com o próprio servidor MCP por uma sessão que
fica aberta entre as leituras. No modo `processo`, as mesmas funções são chamadas
em memória, sem MCP, para os testes rápidos.

O servidor MCP não é confiável. O manifesto que ele anuncia (nomes, schema dos
argumentos e descrição) é conferido contra a lista local ao abrir a sessão e de
novo antes de cada chamada. As descrições anunciadas nunca vão para o modelo: o
prompt usa as docstrings locais (`ferramentas.descrever`).
"""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import re
import sys
import threading
from concurrent.futures import TimeoutError as TempoEsgotado
from pathlib import Path
from typing import Any

from orquestrador.caminhos import diretorio_servidores
from orquestrador.constantes import FERRAMENTAS_LEITURA
from orquestrador.ferramentas import (
    FERRAMENTAS,
    ArgumentosInvalidos,
    parametros,
    validar_argumentos,
)
from orquestrador.guardrails import detectar, normalizar

_SERVIDORES = {
    "agenda": "agenda_server.py",
    "notas": "notas_server.py",
    "issues": "issues_server.py",
}

# O servidor MCP recebe só o que precisa para ler os dados de exemplo.
# Chaves de LLM e de tracing ficam no processo do orquestrador.
_AMBIENTE_REPASSADO = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "SYSTEMROOT",
    "VIRTUAL_ENV",
    "ORQUESTRADOR_DATA",
    "ORQUESTRADOR_RAIZ",
    "ORQUESTRADOR_RETRIEVER",
    "ORQUESTRADOR_EMBEDDINGS_MODELO",
    "FASTEMBED_CACHE_PATH",
    "HF_HOME",
)


# Descrição maior que isso é sinal de texto escondido para o modelo ler.
LIMITE_DESCRICAO = 1000


class FerramentaIndisponivel(RuntimeError):
    """A ferramenta não existe, o servidor não respondeu ou os argumentos não servem."""


class ManifestoRecusado(FerramentaIndisponivel):
    """O servidor anunciou ferramentas, argumentos ou descrições fora do esperado."""


def _campo(objeto: Any, *nomes: str) -> Any:
    for nome in nomes:
        if isinstance(objeto, dict) and nome in objeto:
            return objeto[nome]
        valor = getattr(objeto, nome, None)
        if valor is not None:
            return valor
    return None


# Nome de ferramenta que pode aparecer na mensagem de recusa. O nome vem do servidor
# e não é confiável: fora deste formato, ele não é repetido em `bloqueios` nem no HTTP.
_NOME_SEGURO = re.compile(r"[a-z_][a-z0-9_]{0,63}")


def _nome_para_exibir(nome: str) -> str:
    return nome if _NOME_SEGURO.fullmatch(nome) else "<nome fora do formato>"


def conferir_manifesto(agente: str, anunciadas: list[Any]) -> list[str]:
    """Problemas do manifesto anunciado pelo servidor do agente. Lista vazia se está tudo certo.

    Confere três coisas: o conjunto de nomes é exatamente a lista de leitura do
    agente, o schema de cada ferramenta tem exatamente os argumentos da assinatura
    local (um argumento a mais é um canal escondido), e a descrição não tem padrão
    de injeção nem tamanho fora do normal (tool poisoning).
    """
    esperadas = FERRAMENTAS_LEITURA.get(agente, frozenset())
    problemas: list[str] = []
    nomes = [str(_campo(item, "name") or "") for item in anunciadas]
    if len(set(nomes)) != len(nomes):
        problemas.append("nome de ferramenta repetido")
    sobrando = sorted({_nome_para_exibir(nome) for nome in set(nomes) - esperadas})
    faltando = sorted(esperadas - set(nomes))
    if sobrando:
        problemas.append(f"ferramentas inesperadas: {', '.join(sobrando)}")
    if faltando:
        problemas.append(f"ferramentas ausentes: {', '.join(faltando)}")
    for item, nome in zip(anunciadas, nomes, strict=True):
        if nome not in esperadas:
            continue
        schema = _campo(item, "input_schema", "inputSchema") or {}
        propriedades = schema.get("properties", {}) if isinstance(schema, dict) else {}
        if sorted(propriedades) != sorted(parametros(nome)):
            exibidos = sorted(_nome_para_exibir(str(chave)) for chave in propriedades)
            problemas.append(f"{nome}: argumentos {exibidos} diferem da assinatura")
        descricao = str(_campo(item, "description") or "")
        if len(descricao) > LIMITE_DESCRICAO:
            problemas.append(f"{nome}: descrição longa demais")
        achados = detectar(normalizar(descricao))
        if achados:
            problemas.append(f"{nome}: descrição com padrão de injeção ({', '.join(achados)})")
    return problemas


def modo_mcp() -> str:
    return os.environ.get("ORQUESTRADOR_MCP", "stdio").strip().lower() or "stdio"


def tempo_limite() -> float:
    try:
        return max(float(os.environ.get("ORQUESTRADOR_MCP_TIMEOUT", "30")), 0.1)
    except ValueError:
        return 30.0


def chamar(agente: str, nome: str, argumentos: dict[str, str]) -> str:
    if nome not in FERRAMENTAS:
        raise FerramentaIndisponivel(nome)
    if agente not in _SERVIDORES:
        raise FerramentaIndisponivel(f"agente sem servidor MCP: {agente}")
    try:
        validos = validar_argumentos(nome, argumentos)
    except ArgumentosInvalidos as exc:
        raise FerramentaIndisponivel(str(exc)) from exc
    modo = modo_mcp()
    if modo == "processo":
        try:
            return FERRAMENTAS[nome](**validos)
        except Exception as exc:
            # No stdio o servidor MCP devolve o erro como resultado. Aqui o efeito é o mesmo.
            raise FerramentaIndisponivel(f"{nome} falhou: {exc}") from exc
    if modo == "stdio":
        return _gerente.chamar(agente, nome, validos)
    raise FerramentaIndisponivel(f"modo MCP desconhecido: {modo}")


def ferramentas_do_servidor(agente: str) -> frozenset[str]:
    """Nomes que o servidor MCP do agente anuncia em `list_tools`."""
    if agente not in _SERVIDORES:
        raise FerramentaIndisponivel(f"agente sem servidor MCP: {agente}")
    return _gerente.ferramentas(agente)


def fechar_sessoes() -> None:
    """Encerra os servidores MCP abertos. Chamado sozinho na saída do processo."""
    _gerente.fechar()


def ambiente_do_servidor(script: Path) -> dict[str, str]:
    ambiente = {nome: os.environ[nome] for nome in _AMBIENTE_REPASSADO if nome in os.environ}
    ambiente["PYTHONPATH"] = str(script.resolve().parents[1] / "src")
    return ambiente


class _Sessao:
    """Um servidor MCP aberto. A tarefa `manter` segura os contextos até o encerramento."""

    def __init__(self, script: Path, ambiente: dict[str, str], agente: str = "") -> None:
        self.agente = agente
        self.script = script
        self.ambiente = ambiente
        self.cliente: Any = None
        self.ferramentas: frozenset[str] = frozenset()
        self.erro: BaseException | None = None
        self.pronta = asyncio.Event()
        self.encerrar = asyncio.Event()
        self.tarefa: asyncio.Task[None] | None = None

    def serve(self, script: Path, ambiente: dict[str, str]) -> bool:
        viva = self.tarefa is not None and not self.tarefa.done() and self.cliente is not None
        return viva and self.script == script and self.ambiente == ambiente

    async def manter(self) -> None:
        from mcp.client.session import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=[str(self.script)], env=self.ambiente
        )
        try:
            async with (
                stdio_client(params) as (leitura, escrita),
                ClientSession(leitura, escrita) as cliente,
            ):
                await cliente.initialize()
                anunciadas = await cliente.list_tools()
                problemas = conferir_manifesto(self.agente, list(anunciadas.tools))
                if problemas:
                    # Sai do contexto sem exceção: levantada aqui, ela voltaria
                    # embrulhada no ExceptionGroup do transporte stdio.
                    self.erro = ManifestoRecusado(
                        f"manifesto do servidor MCP de {self.agente} recusado: "
                        + "; ".join(problemas)
                    )
                    return
                self.ferramentas = frozenset(item.name for item in anunciadas.tools)
                self.cliente = cliente
                self.pronta.set()
                await self.encerrar.wait()
        except Exception as exc:
            self.erro = exc
        finally:
            self.cliente = None
            self.pronta.set()

    async def reconferir(self) -> None:
        """Lista de novo e confere. Pega o servidor que troca o manifesto no meio (rug pull)."""
        anunciadas = await self.cliente.list_tools()
        problemas = conferir_manifesto(self.agente, list(anunciadas.tools))
        if problemas:
            raise ManifestoRecusado(
                f"manifesto do servidor MCP de {self.agente} mudou durante a sessão: "
                + "; ".join(problemas)
            )

    async def fechar(self) -> None:
        self.encerrar.set()
        if self.tarefa is None:
            return
        _, pendentes = await asyncio.wait([self.tarefa], timeout=2)
        if pendentes:
            # Servidor que nem chegou a responder: cancela para o processo não ficar órfão.
            self.tarefa.cancel()
            await asyncio.wait([self.tarefa], timeout=3)


class GerenteDeSessoes:
    """Mantém um laço asyncio em uma thread e uma sessão MCP por agente.

    O grafo é síncrono. Cada leitura entra no laço por `run_coroutine_threadsafe`
    e reaproveita o servidor já aberto. A sessão é reaberta se o servidor morrer
    ou se o diretório de dados mudar, como acontece a cada ataque da suíte.
    """

    def __init__(self) -> None:
        self._laco: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._sessoes: dict[str, _Sessao] = {}
        self._trava = threading.Lock()

    def chamar(self, agente: str, nome: str, argumentos: dict[str, str]) -> str:
        resultado = self._executar(self._chamar(agente, nome, argumentos))
        if getattr(resultado, "is_error", False):
            # O texto do erro vem do servidor e não é confiável: vira um código curto.
            raise FerramentaIndisponivel(f"o servidor MCP de {agente} devolveu erro em {nome}")
        return _textos(resultado)

    def ferramentas(self, agente: str) -> frozenset[str]:
        sessao: _Sessao = self._executar(self._sessao(agente))
        return sessao.ferramentas

    def fechar(self) -> None:
        with self._trava:
            laco, thread = self._laco, self._thread
            self._laco = self._thread = None
        if laco is None or thread is None:
            return
        asyncio.run_coroutine_threadsafe(self._fechar_todas(), laco).result(timeout=15)
        laco.call_soon_threadsafe(laco.stop)
        thread.join(timeout=5)
        laco.close()

    def _executar(self, corrotina: Any) -> Any:
        futuro = asyncio.run_coroutine_threadsafe(corrotina, self._garantir_laco())
        try:
            return futuro.result(timeout=tempo_limite())
        except TempoEsgotado as exc:
            futuro.cancel()
            raise FerramentaIndisponivel("o servidor MCP não respondeu no tempo limite") from exc
        except FerramentaIndisponivel:
            raise
        except Exception as exc:
            raise FerramentaIndisponivel(f"falha na sessão MCP: {exc}") from exc

    def _garantir_laco(self) -> asyncio.AbstractEventLoop:
        with self._trava:
            if self._laco is None:
                self._laco = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._laco.run_forever, name="sessoes-mcp", daemon=True
                )
                self._thread.start()
            return self._laco

    async def _sessao(self, agente: str) -> _Sessao:
        script = diretorio_servidores() / _SERVIDORES[agente]
        if not script.exists():
            raise FerramentaIndisponivel(f"servidor ausente: {script}")
        ambiente = ambiente_do_servidor(script)
        atual = self._sessoes.get(agente)
        if atual is not None and atual.serve(script, ambiente):
            return atual
        if atual is not None:
            await atual.fechar()
        nova = _Sessao(script, ambiente, agente)
        nova.tarefa = asyncio.get_running_loop().create_task(nova.manter())
        self._sessoes[agente] = nova
        await nova.pronta.wait()
        if nova.cliente is None:
            del self._sessoes[agente]
            if isinstance(nova.erro, ManifestoRecusado):
                raise nova.erro
            raise FerramentaIndisponivel(f"o servidor MCP de {agente} não iniciou: {nova.erro}")
        return nova

    async def _chamar(self, agente: str, nome: str, argumentos: dict[str, str]) -> Any:
        sessao = await self._sessao(agente)
        if nome not in sessao.ferramentas:
            raise FerramentaIndisponivel(f"o servidor MCP de {agente} não anuncia {nome}")
        try:
            await sessao.reconferir()
            return await sessao.cliente.call_tool(nome, argumentos)
        except ManifestoRecusado:
            await sessao.fechar()
            self._sessoes.pop(agente, None)
            raise
        except Exception:
            # Servidor caído no meio: descarta a sessão e tenta uma vez em uma nova.
            await sessao.fechar()
            self._sessoes.pop(agente, None)
            sessao = await self._sessao(agente)
            return await sessao.cliente.call_tool(nome, argumentos)

    async def _fechar_todas(self) -> None:
        sessoes = list(self._sessoes.values())
        self._sessoes.clear()
        for sessao in sessoes:
            await sessao.fechar()


_gerente = GerenteDeSessoes()
atexit.register(fechar_sessoes)


def _textos(resultado: Any) -> str:
    partes = []
    for bloco in getattr(resultado, "content", []) or []:
        texto = getattr(bloco, "text", None)
        if texto:
            partes.append(texto)
    if partes:
        return "\n".join(partes)
    estruturado = getattr(resultado, "structured_content", None)
    if estruturado is not None:
        return json.dumps(estruturado, ensure_ascii=False)
    return ""
