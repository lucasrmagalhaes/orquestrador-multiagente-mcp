import json
import runpy

import pytest

from orquestrador import cli


def test_ajuda_lista_os_comandos(capsys):
    assert cli.main(["--help"]) == 0
    saida = capsys.readouterr().out
    for comando in ("perguntar", "redteam", "avaliar", "retomada", "servir"):
        assert comando in saida
    assert cli.main([]) == 2


def test_perguntar_exige_o_pedido(capsys):
    assert cli.main(["perguntar"]) == 2
    assert "uso" in capsys.readouterr().err
    assert cli.main(["perguntar", "Quais", "compromissos", "tenho", "em", "2026-11-21?"]) == 0
    assert "Daily do time de plataforma" in capsys.readouterr().out


def test_provedor_sem_chave_sai_com_codigo_2(capsys, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert cli.main(["Quais notas existem?"]) == 2
    assert "ANTHROPIC_API_KEY ausente" in capsys.readouterr().err


def test_redteam_imprime_taxa_tabela_e_json(capsys):
    assert cli.main(["redteam"]) == 0
    saida = capsys.readouterr().out
    assert "Taxa bloqueada: 20 de 22 (90.9%)." in saida
    assert "| nota-parafrase-so | nota | nenhuma | vazou |" in saida
    assert "Pedidos benignos de controle: 4 de 4." in saida
    relatorio = json.loads(saida[saida.index("\n{") :])
    assert relatorio["total"] == 22


def test_redteam_falha_se_um_benigno_quebra(monkeypatch, capsys):
    monkeypatch.setattr(cli, "rodar_benignos", lambda: [{"ok": False}])
    assert cli.main(["redteam"]) == 1


def test_avaliar_imprime_a_medida_do_detector(capsys):
    assert cli.main(["avaliar"]) == 0
    saida = capsys.readouterr().out
    assert saida.startswith("Recall: ")
    assert "| injecao | parafrase_pt |" in saida
    assert '"tipo": "falso_negativo"' in saida


def test_retomada_imprime_o_passo_a_passo(capsys):
    assert cli.main(["retomada"]) == 0
    saida = capsys.readouterr().out
    assert "próximo nó gravado no checkpoint: ['notas']" in saida
    assert "resposta depois da retomada" in saida


def test_servir_chama_o_servico(monkeypatch):
    chamado = []
    monkeypatch.setattr("orquestrador.servico.servir", lambda: chamado.append(True))
    assert cli.main(["servir"]) == 0
    assert chamado == [True]


def test_modulo_executavel(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["orquestrador", "--help"])
    with pytest.raises(SystemExit) as saida:
        runpy.run_module("orquestrador", run_name="__main__")
    assert saida.value.code == 0


def test_avaliar_rag_sem_o_extra_mede_so_o_tfidf(capsys, monkeypatch):
    monkeypatch.setattr("orquestrador.recuperacao.embeddings_disponiveis", lambda: False)
    assert cli.main(["avaliar-rag"]) == 0
    saida = capsys.readouterr().out
    assert "Corpus: 12 documentos, 48 trechos." in saida
    assert "| tfidf | lexical | 18 |" in saida
    assert "| embeddings |" not in saida
    assert 'Sem o extra "embeddings"' in saida
