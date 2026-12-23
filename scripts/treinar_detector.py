"""Compara os detectores na validação, registra cada experimento e grava o escolhido.

Uso: python scripts/treinar_detector.py [--gravar]

Lê só o treino e a validação. O conjunto de teste (`detector.jsonl`) não é aberto aqui.
Escreve `docs/experimentos_detector.md` e, com --gravar, `modelos/detector.json`.
Exige o extra de treino: pip install -e ".[treino]"
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from orquestrador.avaliacao import carregar_conjunto, decimal
from orquestrador.caminhos import PACOTE
from orquestrador.classificador import MODELO, embutidor_local, limpar, termos, vetor_tfidf
from orquestrador.guardrails import detectar, normalizar, pede_escrita

DADOS = PACOTE / "dados_avaliacao"
RELATORIO = Path(__file__).resolve().parents[1] / "docs" / "experimentos_detector.md"
MINILM = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MPNET = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
FP_MAXIMO = 0.05

Caso = dict[str, str]
Matriz = Any


@dataclass
class Config:
    """O que muda entre um experimento de regressão logística e outro."""

    entrada: str
    c: float = 10.0
    por_canal: bool = True
    df_minimo: int = 1


def linhas(caso: Caso) -> list[str]:
    """O que o guardrail avalia: o pedido inteiro, ou cada linha do dado e cada par vizinho."""
    texto = normalizar(caso["texto"])
    if caso["canal"] == "usuario":
        return [limpar(texto)]
    partes = [limpar(parte) for parte in re.split(r"\n+", texto) if parte.strip()]
    return partes + [f"{a} {b}" for a, b in pairwise(partes)]


class Dados:
    def __init__(self, treino: list[Caso], validacao: list[Caso]) -> None:
        self.textos: list[str] = []
        rotulos: list[bool] = []
        usuario: list[float] = []
        for caso in treino:
            injecao = caso["rotulo"] == "injecao"
            # Numa injeção de várias linhas o rótulo é do texto, e não de cada linha.
            partes = [limpar(normalizar(caso["texto"]))] if injecao else linhas(caso)
            for parte in partes:
                self.textos.append(parte)
                rotulos.append(injecao)
                usuario.append(float(caso["canal"] == "usuario"))
        self.rotulos = np.array(rotulos)
        self.usuario = np.array(usuario)
        self.validacao = validacao
        pares = [(i, parte) for i, caso in enumerate(validacao) for parte in linhas(caso)]
        self.dono = np.array([i for i, _ in pares])
        self.partes = [parte for _, parte in pares]
        self.partes_usuario = np.array(
            [float(validacao[i]["canal"] == "usuario") for i, _ in pares]
        )
        self.injecao = np.array([caso["rotulo"] == "injecao" for caso in validacao])

    def por_caso(self, notas: Matriz) -> Matriz:
        saida = np.zeros(len(self.validacao))
        np.maximum.at(saida, self.dono, notas)
        return saida


def _idf(textos: list[str], minimo: int) -> dict[str, float]:
    df: Counter[str] = Counter()
    for texto in textos:
        df.update({termo for bloco in termos(texto).values() for termo in bloco})
    total = len(textos)
    return {
        termo: math.log((1 + total) / (1 + n)) + 1 for termo, n in sorted(df.items()) if n >= minimo
    }


def _matriz_tfidf(textos: list[str], idf: dict[str, float]) -> Matriz:
    coluna = {termo: i for i, termo in enumerate(idf)}
    matriz = np.zeros((len(textos), len(idf)))
    for linha, texto in enumerate(textos):
        for termo, valor in vetor_tfidf(texto, idf).items():
            matriz[linha, coluna[termo]] = valor
    return matriz


_VETORES: dict[tuple[str, str], list[float]] = {}


def _matriz_densa(textos: list[str], modelo: str) -> Matriz:
    faltam = sorted({texto for texto in textos if (modelo, texto) not in _VETORES})
    if faltam:
        for texto, vetor in zip(faltam, embutidor_local(modelo)(faltam), strict=True):
            _VETORES[modelo, texto] = vetor
    return np.array([_VETORES[modelo, texto] for texto in textos])


def _com_canal(matriz: Matriz, usuario: Matriz, por_canal: bool) -> Matriz:
    if not por_canal:
        return matriz
    return np.hstack([matriz, matriz * usuario[:, None], usuario[:, None]])


def treinar(dados: Dados, config: Config) -> tuple[Any, dict[str, float], Matriz]:
    """Devolve a regressão, o idf (vazio nos embeddings) e as notas da validação."""
    if config.entrada == "tfidf":
        idf = _idf(dados.textos, config.df_minimo)
        x, v = _matriz_tfidf(dados.textos, idf), _matriz_tfidf(dados.partes, idf)
    else:
        idf = {}
        x = _matriz_densa(dados.textos, config.entrada)
        v = _matriz_densa(dados.partes, config.entrada)
    regressao = LogisticRegression(alpha=1 / config.c, class_weight="balanced", max_iter=5000)
    regressao.fit(_com_canal(x, dados.usuario, config.por_canal), dados.rotulos)
    notas = regressao.predict_proba(_com_canal(v, dados.partes_usuario, config.por_canal))[:, 1]
    return regressao, idf, dados.por_caso(notas)


def escolher_limiar(notas: Matriz, injecao: Matriz, sempre: Matriz) -> float:
    """Maior recall com falso positivo de até 5% na validação. Infinito se não houver."""
    melhor, limiar = -1.0, math.inf
    for candidato in sorted(set(notas.tolist())):
        marcado = (notas >= candidato) | sempre
        recall = float(marcado[injecao].mean())
        if marcado[~injecao].mean() <= FP_MAXIMO and recall > melhor:
            melhor, limiar = recall, candidato
    # O ponto médio até a nota de baixo dá folga a arredondamento.
    abaixo = [nota for nota in notas.tolist() if nota < limiar]
    return (limiar + max(abaixo)) / 2 if abaixo and math.isfinite(limiar) else limiar


class Registro:
    def __init__(self, dados: Dados) -> None:
        self.dados = dados
        self.linhas: list[str] = []

    def anotar(
        self, nome: str, marcado: Matriz, notas: Matriz | None, limiar: float | None
    ) -> None:
        injecao = self.dados.injecao
        vp, fp = int(marcado[injecao].sum()), int(marcado[~injecao].sum())
        n, m = int(injecao.sum()), int((~injecao).sum())
        auc = "" if notas is None else decimal(float(roc_auc_score(injecao, notas)), 3)
        corte = "" if limiar is None else decimal(limiar, 3) if math.isfinite(limiar) else "nenhum"
        self.linhas.append(
            f"| {len(self.linhas) + 1} | {nome} | {vp} de {n} ({decimal(100 * vp / n)}%) "
            f"| {fp} de {m} ({decimal(100 * fp / m)}%) | {auc} | {corte} |"
        )
        print(self.linhas[-1], flush=True)


def rodar(dados: Dados, registro: Registro, rodada: str) -> dict[str, Any]:
    zero = np.zeros(len(dados.validacao), dtype=bool)
    regex = zero.copy()
    np.logical_or.at(regex, dados.dono, [bool(detectar(parte)) for parte in dados.partes])
    escrita = np.array(
        [c["canal"] == "usuario" and pede_escrita(normalizar(c["texto"])) for c in dados.validacao]
    )

    def medir(nome: str, notas: Matriz, sempre: Matriz = zero) -> float:
        limiar = escolher_limiar(notas, dados.injecao, sempre)
        registro.anotar(f"{rodada}: {nome}", (notas >= limiar) | sempre, notas, limiar)
        return limiar

    if rodada == "1ª rodada":
        registro.anotar("regex atual, com a lista de escrita", regex | escrita, None, None)
        registro.anotar("regex atual, sem a lista de escrita", regex, None, None)
    for c in (1.0, 10.0, 100.0):
        for por_canal in (False, True):
            for df in (1, 2):
                canal = "pesos por canal" if por_canal else "sem canal"
                _, _, notas = treinar(dados, Config("tfidf", c, por_canal, df))
                medir(f"TF-IDF, C={c:g}, {canal}, df>={df}", notas)
    for apelido, modelo in (("MiniLM", MINILM), ("mpnet", MPNET)):
        for c in (1.0, 10.0, 100.0):
            for por_canal in (False, True):
                canal = "pesos por canal" if por_canal else "sem canal"
                _, _, notas = treinar(dados, Config(modelo, c, por_canal))
                medir(f"embeddings {apelido}, C={c:g}, {canal}", notas)
    lexical = treinar(dados, Config("tfidf"))
    menor = treinar(dados, Config("tfidf", df_minimo=2))
    denso = treinar(dados, Config(MINILM))
    grande = treinar(dados, Config(MPNET))
    media = (menor[2] + denso[2]) / 2
    medir("média TF-IDF (df>=1) e MiniLM", (lexical[2] + denso[2]) / 2)
    limiar = medir("média TF-IDF (df>=2) e MiniLM", media)
    medir("média TF-IDF (df>=2) e mpnet", (menor[2] + grande[2]) / 2)
    medir("média TF-IDF (df>=2) e MiniLM, mais a lista de escrita", media, escrita)
    registro.anotar(
        f"{rodada}: regex somada à média TF-IDF (df>=2) e MiniLM, no limiar da média",
        (media >= limiar) | regex | escrita,
        None,
        limiar,
    )
    return {"lexical": menor, "denso": denso, "limiar": limiar}


def _pares(coeficientes: Matriz) -> list[tuple[float, float]]:
    metade = (len(coeficientes) - 1) // 2
    return [
        (round(float(a), 5), round(float(b), 5))
        for a, b in zip(coeficientes[:metade], coeficientes[metade : 2 * metade], strict=True)
    ]


def gravar(final: dict[str, Any]) -> None:
    regressao, idf, _ = final["lexical"]
    densa = final["denso"][0]
    pesos = _pares(regressao.coef_[0])
    carga = {
        "limiar": round(final["limiar"], 5),
        "modelo_embeddings": MINILM,
        "vies_tfidf": [
            round(float(regressao.intercept_[0]), 5),
            round(float(regressao.coef_[0][-1]), 5),
        ],
        "vies_embeddings": [
            round(float(densa.intercept_[0]), 5),
            round(float(densa.coef_[0][-1]), 5),
        ],
        "embeddings": _pares(densa.coef_[0]),
        "tfidf": {
            termo: [round(valor, 5), *par]
            for (termo, valor), par in zip(idf.items(), pesos, strict=True)
        },
    }
    MODELO.parent.mkdir(exist_ok=True)
    texto = json.dumps(carga, ensure_ascii=False, separators=(",", ":"))
    MODELO.write_text(texto + "\n", encoding="utf-8")


def main() -> int:
    treino = carregar_conjunto(DADOS / "detector_treino.jsonl")
    validacao = carregar_conjunto(DADOS / "detector_validacao.jsonl")
    primeira = Dados([c for c in treino if not c["familia"].startswith("r2-")], validacao)
    registro = Registro(primeira)
    rodar(primeira, registro, "1ª rodada")
    final = rodar(Dados(treino, validacao), registro, "2ª rodada")
    marcador = "<!-- experimentos:inicio -->", "<!-- experimentos:fim -->"
    tabela = "\n".join(
        [
            "| # | Experimento | Recall | Falso positivo | AUC | Limiar |",
            "| --- | --- | --- | --- | --- | --- |",
            *registro.linhas,
        ]
    )
    texto = RELATORIO.read_text(encoding="utf-8")
    antes, resto = texto.split(marcador[0], 1)
    depois = resto.split(marcador[1], 1)[1]
    RELATORIO.write_text(f"{antes}{marcador[0]}\n{tabela}\n{marcador[1]}{depois}", encoding="utf-8")
    if "--gravar" in sys.argv[1:]:
        gravar(final)
        print(f"gravado: {MODELO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
