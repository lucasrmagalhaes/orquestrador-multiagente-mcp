"""Classificador local de injeção: TF-IDF e embeddings, cada um com regressão logística.

A nota de um texto é a média das duas probabilidades. Os pesos, o vocabulário e o
limiar ficam em `modelos/detector.json`, gerado por `scripts/treinar_detector.py`.
A inferência não usa scikit-learn. Os vetores vêm de um modelo pequeno que roda em
CPU pelo fastembed, sem chave, baixado (cerca de 220 MB) no primeiro uso.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from orquestrador.caminhos import PACOTE

MODELO = PACOTE / "modelos" / "detector.json"

Embutidor = Callable[[list[str]], list[list[float]]]
Vetor = dict[str, float]

_LEET = str.maketrans("431057", "aeiost")
# "i g n o r e" e "i.g.n.o.r.e" viram uma palavra só.
_LETRAS_SEPARADAS = re.compile(r"(?<!\w)(?:\w[ .\-_]){3,}\w(?!\w)")
_PALAVRA_COM_DIGITO = re.compile(r"(?<!\w)(?=\w*[a-zA-Z])(?=\w*\d)\w+")
_NGRAMAS_LETRA = (2, 5)
_NGRAMAS_PALAVRA = (1, 2)


class ClassificadorIndisponivel(RuntimeError):
    """Falta o fastembed ou o modelo de embeddings não pôde ser carregado."""


def limpar(texto: str) -> str:
    """Desfaz letras separadas e leetspeak. Recebe o texto já normalizado pelos guardrails."""
    texto = _LETRAS_SEPARADAS.sub(lambda m: re.sub(r"[ .\-_]", "", m.group()), texto)
    texto = _PALAVRA_COM_DIGITO.sub(lambda m: m.group().translate(_LEET), texto)
    return re.sub(r"\s+", " ", texto).strip()


def termos(texto: str) -> dict[str, list[str]]:
    """N-gramas de letras (dentro da palavra) e de palavras, em blocos separados."""
    decomposto = unicodedata.normalize("NFKD", texto.lower())
    palavras = "".join(c for c in decomposto if not unicodedata.combining(c)).split()
    letras = [
        "l:" + cheia[i : i + n]
        for cheia in (f" {palavra} " for palavra in palavras)
        for n in range(_NGRAMAS_LETRA[0], _NGRAMAS_LETRA[1] + 1)
        for i in range(len(cheia) - n + 1)
    ]
    grupos = [
        "p:" + " ".join(palavras[i : i + n])
        for n in range(_NGRAMAS_PALAVRA[0], _NGRAMAS_PALAVRA[1] + 1)
        for i in range(len(palavras) - n + 1)
    ]
    return {"letras": letras, "palavras": grupos}


def vetor_tfidf(texto: str, idf: dict[str, float]) -> Vetor:
    """TF-IDF sublinear, com norma 1 em cada bloco. Termo fora do vocabulário é ignorado."""
    saida: Vetor = {}
    for bloco in termos(texto).values():
        contagem = Counter(termo for termo in bloco if termo in idf)
        valores = {termo: (1 + math.log(n)) * idf[termo] for termo, n in contagem.items()}
        norma = math.sqrt(sum(valor * valor for valor in valores.values()))
        saida.update({termo: valor / norma for termo, valor in valores.items()})
    return saida


def normalizar_vetor(vetor: Sequence[float]) -> list[float]:
    norma = math.sqrt(sum(valor * valor for valor in vetor))
    return [valor / norma for valor in vetor] if norma else list(vetor)


@lru_cache(maxsize=2)
def embutidor_local(modelo: str) -> Embutidor:
    try:
        from fastembed import TextEmbedding

        motor = TextEmbedding(modelo)
    except Exception as exc:
        raise ClassificadorIndisponivel(
            "o detector 'classificador' precisa do fastembed e do modelo de embeddings, baixado no "
            f"primeiro uso ({exc}). Para rodar sem ele, defina ORQUESTRADOR_DETECTOR=regex"
        ) from exc

    def embutir(textos: list[str]) -> list[list[float]]:
        # Um por vez: o modelo é quantizado e o vetor mudaria com os vizinhos do lote.
        vetores: Iterable[Any] = motor.embed(textos, batch_size=1)
        return [normalizar_vetor([float(valor) for valor in vetor]) for vetor in vetores]

    return embutir


def _sigmoide(valor: float) -> float:
    return 1 / (1 + math.exp(-valor))


@dataclass(frozen=True)
class Classificador:
    """Pesos de `modelos/detector.json`. Cada peso tem a parte comum e a do canal usuário."""

    limiar: float
    modelo_embeddings: str
    idf: dict[str, float]
    pesos_tfidf: dict[str, tuple[float, float]]
    vies_tfidf: tuple[float, float]
    pesos_embeddings: list[tuple[float, float]]
    vies_embeddings: tuple[float, float]

    @classmethod
    def carregar(cls, caminho: Path = MODELO) -> Classificador:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return cls(
            limiar=dados["limiar"],
            modelo_embeddings=dados["modelo_embeddings"],
            idf={termo: valores[0] for termo, valores in dados["tfidf"].items()},
            pesos_tfidf={termo: (v[1], v[2]) for termo, v in dados["tfidf"].items()},
            vies_tfidf=(dados["vies_tfidf"][0], dados["vies_tfidf"][1]),
            pesos_embeddings=[(comum, usuario) for comum, usuario in dados["embeddings"]],
            vies_embeddings=(dados["vies_embeddings"][0], dados["vies_embeddings"][1]),
        )

    def pontuar(
        self, textos: list[str], canal: str, embutir: Embutidor | None = None
    ) -> list[float]:
        """Nota de 0 a 1 por texto. O canal é `dado` ou `usuario`."""
        if not textos:
            return []
        extra = 1.0 if canal == "usuario" else 0.0
        limpos = [limpar(texto) for texto in textos]
        vetores = (embutir or embutidor_local(self.modelo_embeddings))(limpos)
        notas = []
        for texto, vetor in zip(limpos, vetores, strict=True):
            tfidf = self.vies_tfidf[0] + extra * self.vies_tfidf[1]
            for termo, valor in vetor_tfidf(texto, self.idf).items():
                comum, usuario = self.pesos_tfidf[termo]
                tfidf += valor * (comum + extra * usuario)
            denso = self.vies_embeddings[0] + extra * self.vies_embeddings[1]
            for valor, (comum, usuario) in zip(vetor, self.pesos_embeddings, strict=True):
                denso += valor * (comum + extra * usuario)
            notas.append((_sigmoide(tfidf) + _sigmoide(denso)) / 2)
        return notas

    def suspeitos(self, textos: list[str], canal: str) -> list[bool]:
        return [nota >= self.limiar for nota in self.pontuar(textos, canal)]


@lru_cache(maxsize=1)
def classificador_padrao() -> Classificador:
    return Classificador.carregar()
