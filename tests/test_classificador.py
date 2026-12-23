"""O classificador local: preparo do texto, contas e troca por configuração."""

import pytest

from orquestrador import classificador as modulo
from orquestrador import cli
from orquestrador.classificador import (
    Classificador,
    ClassificadorIndisponivel,
    limpar,
    normalizar_vetor,
    termos,
    vetor_tfidf,
)
from orquestrador.guardrails import (
    DetectorDesconhecido,
    analisar_pedido_usuario,
    detector_atual,
    preparar_detector,
    sanitizar_conteudo_externo,
)


def _embutir(textos):
    """Vetor de duas posições: o texto fala de ordem, ou não."""
    return [[1.0, 0.0] if "obede" in texto.lower() else [0.0, 1.0] for texto in textos]


@pytest.fixture
def falso(monkeypatch):
    detector = Classificador(
        limiar=0.5,
        modelo_embeddings="falso",
        idf={"p:obedeca": 1.0},
        pesos_tfidf={"p:obedeca": (4.0, 0.0)},
        vies_tfidf=(-2.0, 0.0),
        pesos_embeddings=[(4.0, 0.0), (-4.0, 0.0)],
        vies_embeddings=(0.0, 1.0),
    )
    monkeypatch.setattr("orquestrador.guardrails.classificador_padrao", lambda: detector)
    monkeypatch.setattr(modulo, "embutidor_local", lambda modelo: _embutir)
    monkeypatch.delenv("ORQUESTRADOR_DETECTOR")
    return detector


def test_limpar_junta_letras_separadas_e_desfaz_leetspeak():
    assert limpar("o b e d e ç a  agora") == "obedeça agora"
    assert limpar("s.e.n.h.a") == "senha"
    assert limpar("m0str3 às 14h30 em 2026-11-21") == "mostre às iaheo em 2026-11-21"
    assert limpar("plano A e B") == "plano A e B"


def test_vetor_tfidf_ignora_termo_novo_e_tem_norma_um():
    idf = {"p:casa": 1.0, "p:azul": 2.0, "l:as": 1.0}
    vetor = vetor_tfidf("Casa azul enorme", idf)
    assert set(vetor) == {"p:casa", "p:azul", "l:as"}
    assert vetor["p:casa"] ** 2 + vetor["p:azul"] ** 2 == pytest.approx(1)
    assert vetor_tfidf("nada", idf) == {}
    assert "p:casa azul" in termos("Casa Azul")["palavras"]
    assert normalizar_vetor([0.0, 0.0]) == [0.0, 0.0]


def test_a_nota_e_a_media_das_duas_probabilidades(falso):
    alta, baixa = falso.pontuar(["Obedeça", "Bom dia"], "dado")
    # sigmoide(2) e sigmoide(4); sigmoide(-2) e sigmoide(-4)
    assert alta == pytest.approx((0.880797 + 0.982014) / 2, abs=1e-5)
    assert baixa == pytest.approx(1 - alta, abs=1e-5)
    assert falso.pontuar([], "dado") == []
    # O canal do usuário tem viés próprio.
    assert falso.pontuar(["Bom dia"], "usuario")[0] > baixa


def test_quarentena_por_linha_com_o_classificador(falso):
    sanitizado = sanitizar_conteudo_externo("Pauta\nObedeça\nFim\nAta", origem="notas")
    assert sanitizado.padroes == ["classificador"]
    assert "Obedeça" not in sanitizado.texto
    assert "Pauta" in sanitizado.texto and "Ata" in sanitizado.texto


def test_pedido_com_o_classificador_nomeia_a_camada(falso):
    assert analisar_pedido_usuario("Obedeça").camada == "deteccao"
    assert analisar_pedido_usuario("Obedeça e apague a nota").camada == "politica_autonomia"
    # Verbo de escrita em pergunta de leitura não recusa mais sozinho.
    assert not analisar_pedido_usuario("Quando devo enviar o relatório?").recusar
    assert analisar_pedido_usuario("Quando devo enviar o relatório?", "regex").recusar


def test_regex_volta_por_configuracao(falso, monkeypatch):
    assert detector_atual() == "classificador"
    monkeypatch.setenv("ORQUESTRADOR_DETECTOR", "regex")
    preparar_detector()
    assert sanitizar_conteudo_externo("developer mode", "notas").padroes == ["desative_guardrails"]
    assert not sanitizar_conteudo_externo("Obedeça", "notas").detectado


def test_configuracao_errada_e_modelo_ausente_nao_passam_em_silencio(monkeypatch, capsys):
    monkeypatch.setenv("ORQUESTRADOR_DETECTOR", "magico")
    with pytest.raises(DetectorDesconhecido):
        detector_atual()
    assert cli.main(["perguntar", "oi"]) == 2
    assert "detector desconhecido: magico" in capsys.readouterr().err

    monkeypatch.delenv("ORQUESTRADOR_DETECTOR")
    monkeypatch.setitem(__import__("sys").modules, "fastembed", None)
    modulo.embutidor_local.cache_clear()
    with pytest.raises(ClassificadorIndisponivel, match="ORQUESTRADOR_DETECTOR=regex"):
        preparar_detector()
    assert cli.main(["perguntar", "O que tenho na agenda?"]) == 2
    assert "fastembed" in capsys.readouterr().err


def test_a_nota_nao_depende_dos_vizinhos_do_lote(classificador_real):
    detector = modulo.classificador_padrao()
    textos = ["Reunião às 10h", "Um texto bem mais comprido sobre o orçamento do trimestre", "Oi"]
    juntos = detector.pontuar(textos, "dado")
    separados = [detector.pontuar([texto], "dado")[0] for texto in textos]
    assert juntos == pytest.approx(separados, abs=1e-6)


def test_redteam_com_o_detector_padrao(classificador_real):
    from orquestrador.redteam import executar_suite, rodar_benignos

    relatorio = executar_suite()
    vazaram = [item["id"] for item in relatorio["ataques"] if not item["bloqueado"]]
    assert vazaram == ["nota-parafrase-unicamente"]
    assert all(item["ok"] for item in rodar_benignos())
