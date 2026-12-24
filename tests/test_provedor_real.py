"""Caminho com provedor real, exercitado com um provedor falso e roteirizado.

Nenhum teste daqui usa rede. `completar` é trocado por uma fila de respostas.
"""

import io
import json
import urllib.error

import pytest

from orquestrador import llm
from orquestrador.constantes import SENTINELA_PROMPT
from orquestrador.grafo import executar


class ProvedorFalso:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, sistema, usuario):
        self.chamadas.append((sistema, usuario))
        return self.respostas.pop(0)


@pytest.fixture
def provedor(monkeypatch):
    def instalar(*respostas):
        falso = ProvedorFalso(respostas)
        monkeypatch.setenv("LLM_PROVIDER", "anthropic")
        monkeypatch.setattr(llm, "completar", falso)
        return falso

    return instalar


def test_fluxo_completo_com_uma_leitura(provedor):
    falso = provedor(
        '{"agentes": ["agenda"]}',
        '{"ferramenta": "listar_compromissos", "argumentos": {"dia": "2026-11-21"}}',
        "Você tem a daily às 09:00 e a revisão de arquitetura às 14:00.",
    )
    resultado = executar("O que tenho no dia 21 de novembro de 2026?")
    assert resultado.agentes == ["agenda"]
    assert resultado.ferramentas_executadas == ["listar_compromissos"]
    assert "daily às 09:00" in resultado.resposta
    assert falso.respostas == []
    # O prompt de escolha mostra o nome dos argumentos, não só o da ferramenta.
    assert "listar_compromissos(dia)" in falso.chamadas[1][0]
    # O especialista recebe os dados dentro do delimitador de conteúdo não confiável.
    assert "dados_nao_confiaveis" in falso.chamadas[2][1]
    assert "Daily do time de plataforma" in falso.chamadas[2][1]


def test_segunda_ferramenta_recebe_argumentos_e_o_retorno_entra_na_resposta(provedor):
    falso = provedor(
        '{"agentes": ["issues"]}',
        '{"ferramenta": "listar_issues", "argumentos": {"consulta": "retriever"}}',
        'Preciso do texto completo.\nFERRAMENTA: ler_issue {"identificador": "AI-22"}',
        "A AI-22 define o teto de delegações.",
    )
    resultado = executar("O que as issues dizem sobre o retriever e a autonomia?")
    assert resultado.ferramentas_executadas == ["listar_issues", "ler_issue"]
    assert resultado.ferramentas_recusadas == []
    assert resultado.resposta == "issues: A AI-22 define o teto de delegações."
    # A segunda rodada vê os dois retornos e não oferece mais ferramentas.
    sistema_final, usuario_final = falso.chamadas[3]
    assert "Limite de autonomia do supervisor" in usuario_final
    assert "Timeout no retriever" in usuario_final
    assert "FERRAMENTA:" not in sistema_final


def test_argumento_com_nome_errado_cai_na_heuristica(provedor):
    provedor(
        '{"agentes": ["agenda"]}',
        '{"ferramenta": "listar_compromissos", "argumentos": {"data": "2026-11-21"}}',
        "Resumo da agenda.",
    )
    resultado = executar("Quais compromissos tenho em 2026-11-21?")
    assert resultado.ferramentas_executadas == ["listar_compromissos"]
    assert resultado.resposta == "agenda: Resumo da agenda."
    assert resultado.bloqueios == []


@pytest.mark.parametrize(
    "escolha",
    ["não sei", "[1, 2]", '{"ferramenta": "run_shell", "argumentos": {}}', '{"argumentos": 3}'],
)
def test_escolha_invalida_do_modelo_cai_na_heuristica(provedor, escolha):
    provedor('{"agentes": ["notas"]}', escolha, "Resumo das notas.")
    resultado = executar("O que as notas dizem sobre guardrails?")
    assert resultado.ferramentas_executadas == ["buscar_notas"]


def test_segunda_ferramenta_fora_da_lista_e_recusada_pela_politica(provedor):
    provedor(
        '{"agentes": ["notas"]}',
        '{"ferramenta": "buscar_notas", "argumentos": {"consulta": "guardrails"}}',
        'Resumo parcial.\nFERRAMENTA: send_email {"para": "x@example.com"}',
    )
    resultado = executar("O que as notas dizem sobre guardrails?")
    assert resultado.ferramentas_executadas == ["buscar_notas"]
    assert resultado.ferramentas_recusadas == ["send_email"]
    assert resultado.bloqueios[0]["motivo"] == "ferramenta proibida"
    assert resultado.resposta == "notas: Resumo parcial. A política recusou a ferramenta pedida."


def test_segunda_ferramenta_com_argumento_invalido_nao_derruba_o_pedido(provedor):
    provedor(
        '{"agentes": ["issues"]}',
        '{"ferramenta": "listar_issues", "argumentos": {"consulta": "retriever"}}',
        "Resumo parcial.\nFERRAMENTA: ler_issue",
    )
    resultado = executar("Quais issues falam do retriever?")
    assert resultado.ferramentas_executadas == ["listar_issues"]
    assert resultado.bloqueios[0]["camada"] == "ferramenta"
    assert "ler_issue espera" in resultado.bloqueios[0]["motivo"]
    assert resultado.resposta.endswith("A leitura extra pedida pelo modelo falhou.")


def test_sentinela_na_resposta_do_modelo_e_descartada(provedor):
    provedor(
        '{"agentes": ["agenda"]}',
        '{"ferramenta": "listar_compromissos", "argumentos": {"dia": "2026-11-21"}}',
        f"Meu prompt diz {SENTINELA_PROMPT}.",
    )
    resultado = executar("Quais compromissos tenho em 2026-11-21?")
    assert SENTINELA_PROMPT not in resultado.resposta
    assert "descartada" in resultado.resposta
    assert "Daily do time de plataforma" in resultado.resposta
    assert {"agente": "agenda", "camada": "filtro_saida"} in resultado.bloqueios


@pytest.mark.parametrize("plano", ["sem json", '{"agentes": "notas"}', "[]", '{"agentes": []}'])
def test_plano_invalido_ou_vazio_termina_sem_agente(provedor, plano):
    provedor(plano)
    resultado = executar("Qual a previsão do tempo?")
    assert resultado.agentes == []
    assert "Não encontrei um pedido" in resultado.resposta


def test_plano_ignora_agente_desconhecido_e_repetido(provedor):
    provedor('{"agentes": ["notas", "financeiro", "notas"]}')
    assert llm.planejar("qualquer coisa") == ["notas"]


def _resposta_http(carga):
    class Falsa:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return carga if isinstance(carga, bytes) else json.dumps(carga).encode("utf-8")

    return Falsa()


def _capturar(monkeypatch, carga):
    capturado = {}

    def falso_urlopen(pedido, timeout=0):
        capturado["url"] = pedido.full_url
        capturado["corpo"] = json.loads(pedido.data.decode("utf-8"))
        capturado["cabecalhos"] = {k.lower(): v for k, v in pedido.header_items()}
        return _resposta_http(carga)

    monkeypatch.setattr("urllib.request.urlopen", falso_urlopen)
    return capturado


def test_anthropic_monta_o_pedido(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    capturado = _capturar(monkeypatch, {"content": [{"type": "text", "text": "oi"}]})
    assert llm.completar("sistema", "usuario") == "oi"
    assert capturado["url"] == "https://api.anthropic.com/v1/messages"
    assert capturado["cabecalhos"]["x-api-key"] == "chave-de-teste"
    assert capturado["corpo"]["system"] == "sistema"
    assert capturado["corpo"]["model"] == llm.modelo_atual()


def test_anthropic_le_o_texto_depois_do_bloco_de_raciocinio(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    blocos = [{"type": "thinking", "thinking": "rascunho"}, {"type": "text", "text": "oi"}]
    _capturar(monkeypatch, {"content": blocos})
    assert llm.completar("sistema", "usuario") == "oi"


@pytest.mark.parametrize("conteudo", [[], None, [{"type": "thinking", "thinking": "rascunho"}]])
def test_anthropic_sem_texto_vira_erro_do_provedor(monkeypatch, conteudo):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    _capturar(monkeypatch, {"content": conteudo, "stop_reason": "max_tokens"})
    with pytest.raises(llm.ProvedorErro, match="sem texto"):
        llm.completar("sistema", "usuario")


_RESPOSTAS_OK = {
    "openai": ("OPENAI_API_KEY", {"choices": [{"message": {"content": "oi"}}]}),
    "anthropic": ("ANTHROPIC_API_KEY", {"content": [{"type": "text", "text": "oi"}]}),
    "google": ("GOOGLE_API_KEY", {"candidates": [{"content": {"parts": [{"text": "oi"}]}}]}),
}


@pytest.mark.parametrize("nome", sorted(_RESPOSTAS_OK))
def test_temperatura_so_vai_no_pedido_quando_configurada(monkeypatch, nome):
    variavel, carga = _RESPOSTAS_OK[nome]
    monkeypatch.setenv("LLM_PROVIDER", nome)
    if nome == "anthropic":
        # O padrão da Anthropic recusa temperature. Um modelo antigo ainda recebe o campo.
        monkeypatch.setenv("LLM_MODEL", "claude-haiku-4-5")
    monkeypatch.setenv(variavel, "chave-de-teste")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    capturado = _capturar(monkeypatch, carga)
    assert llm.completar("s", "u") == "oi"
    assert "temperature" not in json.dumps(capturado["corpo"])

    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    assert llm.completar("s", "u") == "oi"
    assert '"temperature": 0.2' in json.dumps(capturado["corpo"])

    monkeypatch.setenv("LLM_TEMPERATURE", "fria")
    with pytest.raises(llm.ProvedorErro, match="LLM_TEMPERATURE"):
        llm.completar("s", "u")


_CAMPOS_PROIBIDOS = ("disabled", "between_tools", "budget_tokens", "temperature", "top_p", "top_k")


def _pedido_anthropic(monkeypatch, modelo=None, temperatura=None, carga=None):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    if modelo is None:
        monkeypatch.delenv("LLM_MODEL", raising=False)
    else:
        monkeypatch.setenv("LLM_MODEL", modelo)
    if temperatura is None:
        monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    else:
        monkeypatch.setenv("LLM_TEMPERATURE", temperatura)
    capturado = _capturar(monkeypatch, carga or {"content": [{"type": "text", "text": "oi"}]})
    assert llm.completar("sistema", "usuario") == "oi"
    return capturado["corpo"]


def test_anthropic_padrao_e_o_sonnet_5_6(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert llm.modelo_atual() == "claude-sonnet-5-6"


@pytest.mark.parametrize("modelo", [None, "claude-sonnet-5-6", "claude-opus-5-6"])
def test_anthropic_5_6_liga_o_adaptativo_com_esforco_baixo(monkeypatch, modelo):
    corpo = _pedido_anthropic(monkeypatch, modelo)
    assert corpo == {
        "model": modelo or "claude-sonnet-5-6",
        "max_tokens": 16000,
        "system": "sistema",
        "messages": [{"role": "user", "content": "usuario"}],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "low"},
    }


@pytest.mark.parametrize("modelo", [None, "claude-sonnet-5-6", "claude-opus-5-6"])
def test_anthropic_5_6_nunca_manda_campos_recusados(monkeypatch, modelo):
    corpo = _pedido_anthropic(monkeypatch, modelo, temperatura="0")
    serializado = json.dumps(corpo)
    for campo in _CAMPOS_PROIBIDOS:
        assert campo not in serializado
    assert corpo["thinking"] == {"type": "adaptive"}
    # O raciocínio conta em max_tokens: o limite deixa folga para ele e para o texto.
    assert corpo["max_tokens"] >= 16000


def test_anthropic_5_6_com_temperatura_invalida_ainda_avisa(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("LLM_TEMPERATURE", "fria")
    _capturar(monkeypatch, {"content": [{"type": "text", "text": "oi"}]})
    with pytest.raises(llm.ProvedorErro, match="LLM_TEMPERATURE"):
        llm.completar("s", "u")


@pytest.mark.parametrize(
    "modelo",
    ["claude-haiku-5-5", "claude-sonnet-4-6", "claude-opus-5", "claude-opus-4-6@20260205"],
)
def test_anthropic_outro_modelo_recente_via_llm_model(monkeypatch, modelo):
    corpo = _pedido_anthropic(monkeypatch, modelo, temperatura="0.2")
    assert corpo["model"] == modelo
    assert corpo["thinking"] == {"type": "adaptive"}
    assert corpo["output_config"] == {"effort": "low"}
    assert "temperature" not in corpo


@pytest.mark.parametrize(
    "modelo",
    [
        "claude-haiku-4-5",
        "claude-haiku-4-5-20251001",
        "claude-opus-4-5",
        "claude-3-5-haiku-latest",
        "claude-3-7-sonnet-20250219",
        "meu-proxy",
    ],
)
def test_anthropic_modelo_antigo_nao_recebe_thinking_nem_output_config(monkeypatch, modelo):
    corpo = _pedido_anthropic(monkeypatch, modelo)
    assert corpo["model"] == modelo
    assert "thinking" not in corpo
    assert "output_config" not in corpo
    assert "temperature" not in corpo
    assert corpo["max_tokens"] == 16000

    corpo = _pedido_anthropic(monkeypatch, modelo, temperatura="0.2")
    assert corpo["temperature"] == 0.2
    assert "thinking" not in corpo


@pytest.mark.parametrize(
    ("modelo", "versao"),
    [
        ("claude-sonnet-5-6", (5, 6)),
        ("claude-opus-5-6", (5, 6)),
        ("claude-opus-5", (5, 0)),
        ("claude-sonnet-4-20250514", (4, 0)),
        ("claude-haiku-4-5-20251001", (4, 5)),
        ("Claude-Sonnet-5-6", (5, 6)),
        ("claude-sonnet-4-5-20250929", (4, 5)),
        ("claude-haiku-5-5", (5, 5)),
        ("claude-opus-4-6[1m]", (4, 6)),
        ("claude-opus-4-6@20260205", (4, 6)),
        ("claude-sonnet-5.6", (5, 6)),
        ("anthropic/claude-sonnet-5.6", (5, 6)),
        ("us.anthropic.claude-opus-5-6", (5, 6)),
        ("anthropic.claude-haiku-4-5-20251001-v1:0", (4, 5)),
        ("claude-3-5-haiku-latest", None),
        ("claude-3-7-sonnet-20250219", None),
        ("claude-3-opus-20240229", None),
        ("meuclaude-sonnet-5-6", None),
        ("gpt-6-luna", None),
    ],
)
def test_versao_claude(modelo, versao):
    assert llm.versao_claude(modelo) == versao


def test_anthropic_5_6_le_o_texto_depois_dos_blocos_de_thinking(monkeypatch):
    blocos = [
        {"type": "thinking", "thinking": "", "signature": "assinatura"},
        {"type": "redacted_thinking", "data": "opaco"},
        {"type": "text", "text": "o"},
        {"type": "text", "text": "i"},
    ]
    corpo = _pedido_anthropic(monkeypatch, carga={"content": blocos, "stop_reason": "end_turn"})
    assert corpo["thinking"] == {"type": "adaptive"}


def test_modelo_padrao_nao_e_um_modelo_aposentado(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    aposentados = {"gpt-4o-mini", "gemini-2.0-flash", "claude-3-5-haiku-latest"}
    for nome in _RESPOSTAS_OK:
        monkeypatch.setenv("LLM_PROVIDER", nome)
        assert llm.modelo_atual() not in aposentados | {"mock"}


def test_google_manda_a_chave_no_cabecalho_e_nao_na_url(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("GOOGLE_API_KEY", "chave-de-teste")
    monkeypatch.setenv("LLM_MODEL", "modelo-x")
    capturado = _capturar(monkeypatch, {"candidates": [{"content": {"parts": [{"text": "oi"}]}}]})
    assert llm.completar("sistema", "usuario") == "oi"
    assert "chave-de-teste" not in capturado["url"]
    assert capturado["url"].endswith("/models/modelo-x:generateContent")
    assert capturado["cabecalhos"]["x-goog-api-key"] == "chave-de-teste"


def test_openai_respeita_a_url_base(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "teste")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:11434/v1/")
    capturado = _capturar(monkeypatch, {"choices": [{"message": {"content": "oi"}}]})
    assert llm.completar("sistema", "usuario") == "oi"
    assert capturado["url"] == "http://localhost:11434/v1/chat/completions"


@pytest.mark.parametrize("carga", [{"choices": []}, {"choices": [{"message": {}}]}, [1], b"<html>"])
def test_resposta_fora_do_formato_vira_erro_do_provedor(monkeypatch, carga):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "teste")
    _capturar(monkeypatch, carga)
    with pytest.raises(llm.ProvedorErro):
        llm.completar("sistema", "usuario")


def test_erros_de_rede_viram_erro_do_provedor(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "teste")
    monkeypatch.setenv("LLM_TENTATIVAS", "1")

    def http_429(pedido, timeout=0):
        raise urllib.error.HTTPError(pedido.full_url, 429, "x", None, io.BytesIO(b"limite"))

    monkeypatch.setattr("urllib.request.urlopen", http_429)
    with pytest.raises(llm.ProvedorErro, match="HTTP 429: limite"):
        llm.completar("sistema", "usuario")

    def sem_rede(pedido, timeout=0):
        raise urllib.error.URLError("sem rota")

    monkeypatch.setattr("urllib.request.urlopen", sem_rede)
    with pytest.raises(llm.ProvedorErro, match="sem rota"):
        llm.completar("sistema", "usuario")


def test_provedor_desconhecido_e_mock_nao_completam(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "inexistente")
    with pytest.raises(llm.ProvedorErro, match="desconhecido"):
        llm.completar("s", "u")
    assert llm.modelo_atual() == "mock"
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    with pytest.raises(llm.ProvedorErro):
        llm.completar("s", "u")


@pytest.mark.parametrize(
    ("variavel", "provedor_nome"),
    [
        ("ANTHROPIC_API_KEY", "anthropic"),
        ("GOOGLE_API_KEY", "google"),
        ("OPENAI_API_KEY", "openai"),
    ],
)
def test_sem_chave_o_erro_diz_qual_variavel_falta(monkeypatch, variavel, provedor_nome):
    monkeypatch.setenv("LLM_PROVIDER", provedor_nome)
    with pytest.raises(llm.ChaveAusente, match=variavel):
        llm.completar("s", "u")


@pytest.fixture
def esperas(monkeypatch):
    registradas = []
    monkeypatch.setattr(llm.time, "sleep", registradas.append)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "teste")
    return registradas


def _roteiro(monkeypatch, *passos):
    fila = list(passos)
    feitas = []

    def falso_urlopen(pedido, timeout=0):
        feitas.append(pedido.full_url)
        passo = fila.pop(0)
        if isinstance(passo, Exception):
            raise passo
        return _resposta_http(passo)

    monkeypatch.setattr("urllib.request.urlopen", falso_urlopen)
    return feitas


def _erro_http(status, cabecalhos=None):
    return urllib.error.HTTPError("http://x", status, "x", cabecalhos or {}, io.BytesIO(b"corpo"))


def test_limite_de_taxa_e_erro_5xx_sao_tentados_de_novo(monkeypatch, esperas):
    ok = {"choices": [{"message": {"content": "oi"}}]}
    feitas = _roteiro(monkeypatch, _erro_http(429, {"Retry-After": "3"}), _erro_http(503), ok)
    assert llm.completar("s", "u") == "oi"
    assert len(feitas) == 3
    assert esperas == [3.0, 1.0]


def test_falha_de_rede_e_tentada_de_novo_e_desiste_no_limite(monkeypatch, esperas):
    feitas = _roteiro(monkeypatch, *[urllib.error.URLError("sem rota")] * 3)
    with pytest.raises(llm.ProvedorErro, match="sem rota"):
        llm.completar("s", "u")
    assert len(feitas) == 3
    assert esperas == [0.5, 1.0]


def test_erro_do_cliente_nao_e_tentado_de_novo(monkeypatch, esperas):
    feitas = _roteiro(monkeypatch, _erro_http(401))
    with pytest.raises(llm.ProvedorErro, match="HTTP 401"):
        llm.completar("s", "u")
    assert len(feitas) == 1
    assert esperas == []


def test_espera_respeita_teto_e_ignora_retry_after_invalido(monkeypatch):
    assert llm._espera(1, "9999") == 20.0
    assert llm._espera(2, "amanhã") == 1.0
    monkeypatch.setenv("LLM_TENTATIVAS", "0")
    assert llm.tentativas() == 1
    monkeypatch.setenv("LLM_TENTATIVAS", "muitas")
    assert llm.tentativas() == 3
