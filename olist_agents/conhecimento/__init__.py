"""Base de conhecimento (RAG): políticas versionadas + comentários reais de avaliações.

* `secoes_das_politicas()` quebra os Markdown de `politicas/` em trechos por seção "##".
* `Embeddings` gera vetores com a API da OpenAI e contabiliza os tokens (custo).
Sem chave da OpenAI, as ferramentas caem automaticamente para busca textual do PostgreSQL.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import estimate_cost, settings

PASTA_POLITICAS = Path(__file__).parent / "politicas"


def secoes_das_politicas() -> list[dict[str, str]]:
    trechos = []
    for arquivo in sorted(PASTA_POLITICAS.glob("*.md")):
        linhas = arquivo.read_text(encoding="utf-8").splitlines()
        titulo = next((l.lstrip("# ").strip() for l in linhas if l.startswith("# ")), arquivo.stem)
        secao, corpo = "Visão geral", []

        def fechar() -> None:
            texto = "\n".join(corpo).strip()
            if texto:
                trechos.append({"fonte": titulo, "secao": secao, "texto": f"{titulo} — {secao}\n{texto}"})

        for linha in linhas:
            if linha.startswith("## "):
                fechar()
                secao, corpo = linha[3:].strip(), []
            elif not linha.startswith("# "):
                corpo.append(linha)
        fechar()
    return trechos


class Embeddings:
    """Cliente de embeddings com contagem de tokens para o controle de orçamento."""

    def __init__(self, model: str | None = None) -> None:
        from openai import OpenAI

        self.model = model or settings.embedding_model
        self._client = OpenAI()
        self.tokens = 0

    def lote(self, textos: list[str]) -> list[list[float]]:
        resposta = self._client.embeddings.create(model=self.model, input=textos)
        self.tokens += resposta.usage.total_tokens
        return [item.embedding for item in resposta.data]

    def __call__(self, texto: str) -> list[float]:
        return self.lote([texto])[0]

    @property
    def custo_usd(self) -> float:
        return estimate_cost(self.model, self.tokens, 0)


def criar_embedder() -> Any:
    return Embeddings() if settings.has_openai_key else None
