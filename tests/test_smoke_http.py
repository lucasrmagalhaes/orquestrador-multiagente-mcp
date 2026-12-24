"""O smoke test da demo roda contra o serviço de verdade, em uma porta livre."""

import runpy
import threading
from pathlib import Path

import pytest

from orquestrador.servico import Servidor

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "smoke_http.py"


@pytest.fixture
def base():
    servidor = Servidor(("127.0.0.1", 0))
    threading.Thread(
        target=servidor.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}"
    servidor.shutdown()
    servidor.server_close()


def test_smoke_passa_no_servico_real(base, capsys):
    modulo = runpy.run_path(str(SCRIPT))
    assert modulo["main"](["smoke", base, "5"]) == 0
    saida = capsys.readouterr().out
    assert "smoke ok: /health e 3 pedidos conferidos" in saida
    assert "Daily do time de plataforma" in saida


def test_smoke_falha_quando_a_resposta_muda(base, capsys, monkeypatch):
    modulo = runpy.run_path(str(SCRIPT))
    casos = [
        (
            "quebrado",
            "Quais compromissos tenho em 2026-11-21?",
            {"recusa": True, "contem": "x", "agentes": []},
        )
    ]
    modulo["main"].__globals__["CASOS"] = casos
    assert modulo["main"](["smoke", base, "5"]) == 1
    assert "FALHA em quebrado" in capsys.readouterr().err


def test_smoke_desiste_quando_o_servico_nao_sobe():
    modulo = runpy.run_path(str(SCRIPT))
    with pytest.raises(OSError):
        modulo["esperar"]("http://127.0.0.1:9", 0)
