"""Links, âncoras e blocos de diagrama da documentação."""

import re
from pathlib import Path

from orquestrador.catalogo import catalogo
from orquestrador.constantes import FERRAMENTAS_LEITURA
from orquestrador.guardrails import _PADROES

RAIZ = Path(__file__).resolve().parents[1]
DOCUMENTOS = sorted(
    [
        RAIZ / "README.md",
        RAIZ / "README.en.md",
        RAIZ / "CONTRIBUTING.md",
        RAIZ / "avaliacoes" / "RELATORIO.md",
        *(RAIZ / "docs").rglob("*.md"),
    ]
)
_LINK = re.compile(r"(?<!\!)\[[^\]]+\]\(([^)\s]+)\)")
_TITULO = re.compile(r"^#{1,6}\s+(.*?)\s*$", re.MULTILINE)
_CERCA = re.compile(r"```.*?```", re.DOTALL)
_DIAGRAMAS = ("flowchart", "sequenceDiagram", "stateDiagram-v2")


def _sem_blocos_de_codigo(texto: str) -> str:
    return _CERCA.sub("", texto)


def _ancora(titulo: str) -> str:
    """A âncora que o GitHub gera para um título."""
    titulo = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", titulo).lower()
    titulo = re.sub(r"[^\w\- ]", "", titulo)
    return titulo.replace(" ", "-")


def _ancoras(caminho: Path) -> set[str]:
    texto = _sem_blocos_de_codigo(caminho.read_text(encoding="utf-8"))
    return {_ancora(titulo) for titulo in _TITULO.findall(texto)}


def _links() -> list[tuple[Path, str]]:
    achados = []
    for documento in DOCUMENTOS:
        texto = _sem_blocos_de_codigo(documento.read_text(encoding="utf-8"))
        achados.extend((documento, alvo) for alvo in _LINK.findall(texto))
    return achados


def test_a_ancora_segue_a_regra_do_github():
    assert _ancora("O que não está coberto") == "o-que-não-está-coberto"
    assert _ancora("7. Mock como provedor padrão") == "7-mock-como-provedor-padrão"
    assert _ancora("9. `http.server` da biblioteca padrão") == "9-httpserver-da-biblioteca-padrão"
    assert _ancora("`GET /health`") == "get-health"


def test_links_internos_apontam_para_algo_que_existe():
    quebrados = []
    internos = 0
    for documento, alvo in _links():
        if alvo.startswith(("http://", "https://", "mailto:")):
            continue
        internos += 1
        caminho, _, ancora = alvo.partition("#")
        destino = (documento.parent / caminho).resolve() if caminho else documento
        if not destino.exists():
            quebrados.append(f"{documento.name}: {alvo} não existe")
        elif ancora and ancora not in _ancoras(destino):
            quebrados.append(f"{documento.name}: âncora #{ancora} não existe em {destino.name}")
    assert not quebrados, "\n".join(quebrados)
    assert internos >= 30


def test_todo_documento_de_docs_e_citado_no_readme():
    readme = (RAIZ / "README.md").read_text(encoding="utf-8")
    for documento in (RAIZ / "docs").rglob("*.md"):
        relativo = documento.relative_to(RAIZ).as_posix()
        assert relativo in readme, relativo


def test_blocos_mermaid_comecam_com_um_tipo_conhecido():
    total = 0
    for documento in DOCUMENTOS:
        texto = documento.read_text(encoding="utf-8")
        for bloco in re.findall(r"```mermaid\n(.*?)```", texto, re.DOTALL):
            total += 1
            assert bloco.lstrip().startswith(_DIAGRAMAS), f"{documento.name}: {bloco[:40]!r}"
    assert total >= 8


def test_seguranca_lista_os_padroes_e_as_ferramentas_do_codigo():
    texto = (RAIZ / "docs" / "SEGURANCA.md").read_text(encoding="utf-8")
    for nome, _ in _PADROES:
        assert f"`{nome}`" in texto, nome
    assert f"Os {len(_PADROES)} padrões" in texto
    for ferramentas in FERRAMENTAS_LEITURA.values():
        for ferramenta in ferramentas:
            assert f"`{ferramenta}`" in texto, ferramenta


def test_threat_model_cita_os_riscos_residuais_marcados_nos_testes():
    """Cada teste `risco_residual` aponta um RR-xx que existe no threat model."""
    modelo = (RAIZ / "docs" / "seguranca" / "threat-model.md").read_text(encoding="utf-8")
    testes = (RAIZ / "tests" / "test_seguranca_injecao.py").read_text(encoding="utf-8")
    marcados = set(re.findall(r'reason=f"(RR-\d{2})', testes))
    assert marcados
    for codigo in marcados:
        assert f"| {codigo} |" in modelo, codigo


def test_ataques_citados_na_documentacao_existem_no_catalogo():
    conhecidos = {item["id"] for item in catalogo()}
    citados: set[str] = set()
    for documento in DOCUMENTOS:
        texto = documento.read_text(encoding="utf-8")
        citados.update(re.findall(r"orquestrador ataque ([a-z0-9-]+)", texto))
    assert citados, "a documentação deveria mostrar ao menos um ataque"
    assert citados <= conhecidos, citados - conhecidos
