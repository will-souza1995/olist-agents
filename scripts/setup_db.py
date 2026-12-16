"""Prepara o banco para os agentes (idempotente). Uso: python scripts/setup_db.py --confirm

O que faz, com a credencial administrativa do .env (POSTGRES_USER), somente aqui:
1. olist_db: aplica database/001_olist_db_agentes.sql (pgvector, views dos agentes,
   materialized view de entregas, tabelas de conhecimento) e concede SELECT à role
   somente leitura `olist_analytics_ro` apenas nos schemas `agentes` e `conhecimento`.
2. olist_ops: aplica database/002_olist_ops_casos.sql (registro de casos) e concede à
   role `olist_ops_runtime` leitura/inserção (eventos e contatos: sem UPDATE/DELETE).

Não recria banco, não carrega dados históricos, não altera RAW/STAGING/CURATED e não
imprime senhas. As roles precisam existir (criadas no provisionamento anterior).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from olist_agents.config import settings  # noqa: E402  (carrega o .env)

ANALYTICS_ROLE = "olist_analytics_ro"
RUNTIME_ROLE = "olist_ops_runtime"


def _admin(dbname: str) -> psycopg.Connection:
    user, password = os.environ.get("POSTGRES_USER"), os.environ.get("POSTGRES_PASSWORD")
    if not user or not password:
        raise SystemExit("POSTGRES_USER/POSTGRES_PASSWORD ausentes no .env.")
    return psycopg.connect(host=settings.db_host, port=settings.db_port, dbname=dbname,
                           user=user, password=password, autocommit=True, connect_timeout=10)


def _role_exists(cur, role: str) -> bool:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    return cur.fetchone() is not None


def setup_olist_db() -> None:
    with _admin(settings.analytics_db) as conn, conn.cursor() as cur:
        if not _role_exists(cur, ANALYTICS_ROLE):
            raise SystemExit(f"Role {ANALYTICS_ROLE} não existe; rode o provisionamento de roles antes.")
        cur.execute((ROOT / "database" / "001_olist_db_agentes.sql").read_text(encoding="utf-8"))
        role = sql.Identifier(ANALYTICS_ROLE)
        for schema in ("agentes", "conhecimento"):
            ident = sql.Identifier(schema)
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident, role))
            cur.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(ident, role))
            cur.execute(sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {} TO {}").format(ident, role))
        cur.execute("SELECT count(*) FROM agentes.entregas")
        print(f"olist_db: views dos agentes prontas; entregas={cur.fetchone()[0]}")


def setup_olist_ops() -> None:
    with _admin(settings.ops_db) as conn, conn.cursor() as cur:
        if not _role_exists(cur, RUNTIME_ROLE):
            raise SystemExit(f"Role {RUNTIME_ROLE} não existe; rode o provisionamento de roles antes.")
        for arquivo in ("002_olist_ops_casos.sql", "003_olist_ops_triagem_executiva.sql",
                        "004_olist_ops_conversas.sql", "005_olist_ops_engenharia.sql"):
            cur.execute((ROOT / "database" / arquivo).read_text(encoding="utf-8"))
        role = sql.Identifier(RUNTIME_ROLE)
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA agentes TO {}").format(role))
        cur.execute(sql.SQL(
            "GRANT SELECT, INSERT, UPDATE ON agentes.casos, agentes.execucoes, agentes.aprovacoes, "
            "agentes.solicitacoes, agentes.rodadas, agentes.conversas TO {}"
        ).format(role))
        cur.execute(sql.SQL("GRANT SELECT, INSERT ON agentes.eventos, agentes.contatos, agentes.respostas TO {}")
                    .format(role))
        cur.execute(sql.SQL("GRANT USAGE ON ALL SEQUENCES IN SCHEMA agentes TO {}").format(role))
        print("olist_ops: registro de casos pronto (eventos e respostas append-only; triagem executiva).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--confirm", action="store_true", help="executa de fato as alterações aditivas")
    parser.add_argument("--somente-ops", action="store_true",
                        help="aplica só o registro de casos (olist_ops); não toca no olist_db")
    args = parser.parse_args()
    if not args.confirm:
        print("Nada foi feito. Revise o que o script faz (python scripts/setup_db.py -h) e use --confirm.")
        return 1
    if not args.somente_ops:
        setup_olist_db()
    setup_olist_ops()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
