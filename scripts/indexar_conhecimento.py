"""Monta a base de conhecimento (RAG). Uso:

    python scripts/indexar_conhecimento.py --estimar          # só conta e estima custo (grátis)
    python scripts/indexar_conhecimento.py --confirm          # textos + embeddings (pago, centavos)
    python scripts/indexar_conhecimento.py --confirm --sem-embeddings   # só textos (busca textual)

1. Políticas de `olist_agents/conhecimento/politicas/*.md` → conhecimento.documentos.
2. Comentários de avaliações com nota 1 a 3 → conhecimento.avaliacoes, **com dados
   pessoais redigidos** (e-mail, telefone, CPF, CEP, links) antes de qualquer envio à API.

Usa a credencial administrativa do .env só para gravar no schema `conhecimento`
(aditivo; nada em RAW/STAGING/CURATED é alterado). Idempotente: só gera embeddings
que ainda faltam.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from olist_agents.config import estimate_cost, settings  # noqa: E402
from olist_agents.conhecimento import Embeddings, secoes_das_politicas  # noqa: E402
from olist_agents.pii import redigir  # noqa: E402

LOTE = 200


def _conn() -> psycopg.Connection:
    return psycopg.connect(host=settings.db_host, port=settings.db_port, dbname=settings.analytics_db,
                           user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"])


def _vetor(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def carregar_textos(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        for trecho in secoes_das_politicas():
            cur.execute("""INSERT INTO conhecimento.documentos (fonte, secao, texto) VALUES (%s, %s, %s)
                           ON CONFLICT (fonte, secao) DO UPDATE SET texto = EXCLUDED.texto,
                               embedding = CASE WHEN conhecimento.documentos.texto = EXCLUDED.texto
                                                THEN conhecimento.documentos.embedding END,
                               atualizado_em = now()""", (trecho["fonte"], trecho["secao"], trecho["texto"]))
        cur.execute("""SELECT a.review_id, a.order_id, a.nota, p.uf_cliente, a.criada_em::date AS criada_em,
                              concat_ws(' — ', nullif(trim(a.titulo), ''), trim(a.comentario)) AS texto
                         FROM agentes.avaliacoes a JOIN agentes.pedidos p USING (order_id)
                        WHERE a.nota <= 3 AND coalesce(trim(a.comentario), '') <> ''
                          AND NOT EXISTS (SELECT 1 FROM conhecimento.avaliacoes k WHERE k.review_id = a.review_id)""")
        novos = cur.fetchall()
        redigidos = 0
        for review_id, order_id, nota, uf, criada, texto in novos:
            protegido = redigir(texto)
            redigidos += protegido.houve_redacao
            cur.execute("""INSERT INTO conhecimento.avaliacoes (review_id, order_id, nota, uf_cliente, criada_em, texto)
                           VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (review_id) DO NOTHING""",
                        (review_id, order_id, nota, uf, criada, protegido.texto))
    conn.commit()
    print(f"textos: {len(secoes_das_politicas())} trechos de política; {len(novos)} avaliações novas "
          f"({redigidos} com dados pessoais redigidos)")


def pendentes(conn: psycopg.Connection) -> dict[str, tuple[int, int]]:
    with conn.cursor() as cur:
        resultado = {}
        for tabela in ("documentos", "avaliacoes"):
            cur.execute(f"SELECT count(*), coalesce(sum(length(texto)), 0) FROM conhecimento.{tabela} WHERE embedding IS NULL")
            resultado[tabela] = cur.fetchone()
        return resultado


def gerar_embeddings(conn: psycopg.Connection) -> None:
    embedder = Embeddings()
    for tabela, chave in (("documentos", "id"), ("avaliacoes", "review_id")):
        while True:
            with conn.cursor() as cur:
                cur.execute(f"SELECT {chave}, texto FROM conhecimento.{tabela} WHERE embedding IS NULL LIMIT {LOTE}")
                linhas = cur.fetchall()
                if not linhas:
                    break
                vetores = embedder.lote([t for _, t in linhas])
                cur.executemany(f"UPDATE conhecimento.{tabela} SET embedding = %s::vector WHERE {chave} = %s",
                                [(_vetor(v), k) for (k, _), v in zip(linhas, vetores)])
            conn.commit()
            print(f"  {tabela}: +{len(linhas)} vetores (tokens acumulados {embedder.tokens})")
    print(f"embeddings: {embedder.tokens} tokens, custo estimado US$ {embedder.custo_usd:.4f}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--estimar", action="store_true")
    parser.add_argument("--sem-embeddings", action="store_true")
    args = parser.parse_args()
    if not (args.confirm or args.estimar):
        parser.print_help()
        return 1
    with _conn() as conn:
        if args.confirm:
            carregar_textos(conn)
        faltam = pendentes(conn)
        if not args.confirm:  # estimativa antes de carregar: mede direto na origem
            with conn.cursor() as cur:
                cur.execute("""SELECT count(*), coalesce(sum(length(comentario)), 0) FROM agentes.avaliacoes
                                WHERE nota <= 3 AND coalesce(trim(comentario), '') <> ''""")
                faltam["avaliacoes"] = cur.fetchone()
        caracteres = sum(c for _, c in faltam.values())
        tokens = caracteres // 3  # aproximação conservadora para PT-BR
        print(f"sem embedding: documentos={faltam['documentos'][0]} avaliacoes={faltam['avaliacoes'][0]}; "
              f"≈{tokens} tokens ≈ US$ {estimate_cost(settings.embedding_model, tokens, 0):.4f} "
              f"({settings.embedding_model})")
        if args.confirm and not args.sem_embeddings:
            if not settings.has_openai_key:
                print("OPENAI_API_KEY ausente: embeddings não gerados (a busca textual continua funcionando).")
                return 0
            gerar_embeddings(conn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
