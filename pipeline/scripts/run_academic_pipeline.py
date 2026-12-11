"""Executa o pipeline acadêmico RAW -> STAGING -> CURATED em olist_db.

Reproduz, de forma versionada, a carga da Missão 039-C (que foi feita com um
script temporário). Uso exclusivo para a primeira carga de um ambiente novo:

    python scripts/run_academic_pipeline.py --confirm-first-load

Regras de segurança:
- exige confirmação explícita;
- recusa executar se STAGING ou CURATED já tiverem linhas (não reprocessa nem limpa);
- confere contagens RAW antes e depois (RAW não pode mudar);
- não imprime credenciais nem valores pessoais, apenas contagens.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from src.academic_pipeline import AcademicPipeline  # noqa: E402
from src.ingestion.config import load_database_settings  # noqa: E402
from src.ingestion.manifest import CSV_SPECS  # noqa: E402

CURATED_TABLES = ("customers", "sellers", "product_categories", "products", "orders",
                  "order_items", "order_payments", "order_reviews", "geolocation")


def _counts(cursor, schema: str, tables) -> dict[str, int]:
    result = {}
    for table in tables:
        cursor.execute(psycopg.sql.SQL("SELECT count(*) FROM {}.{}").format(
            psycopg.sql.Identifier(schema), psycopg.sql.Identifier(table)))
        result[table] = cursor.fetchone()[0]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm-first-load", action="store_true",
                        help="confirma a primeira carga STAGING/CURATED neste ambiente")
    args = parser.parse_args()
    if not args.confirm_first_load:
        print("Recusado: informe --confirm-first-load.", file=sys.stderr)
        return 2

    settings = load_database_settings(ROOT.parent / ".env")  # .env único na raiz do projeto
    kwargs = settings.connection_kwargs()
    kwargs["application_name"] = "olist_academic_pipeline"
    raw_tables = [spec.table_name for spec in CSV_SPECS]
    with psycopg.connect(**kwargs, autocommit=False) as connection:
        with connection.cursor() as cursor:
            raw_before = _counts(cursor, "raw", raw_tables)
            staging_before = _counts(cursor, "staging", raw_tables)
            curated_before = _counts(cursor, "curated", CURATED_TABLES)
        connection.commit()
        if any(staging_before.values()) or any(curated_before.values()):
            print("Recusado: STAGING/CURATED já possuem dados; nada foi alterado.", file=sys.stderr)
            return 3
        print(f"raw_total_before={sum(raw_before.values())}")
        started = time.monotonic()
        report = AcademicPipeline(connection).run()
        with connection.cursor() as cursor:
            raw_after = _counts(cursor, "raw", raw_tables)
            curated_after = _counts(cursor, "curated", CURATED_TABLES)
            cursor.execute(
                "SELECT validation_status, count(*) FROM ("
                + " UNION ALL ".join(f"SELECT validation_status FROM staging.{t}" for t in raw_tables)
                + ") s GROUP BY 1 ORDER BY 1")
            statuses = dict(cursor.fetchall())
        connection.commit()
    print(f"duration_seconds={time.monotonic() - started:.1f}")
    print(f"raw_unchanged={raw_before == raw_after}")
    print(f"staging_statuses={statuses}")
    for table, count in curated_after.items():
        print(f"curated.{table}={count}")
    print(f"curated_total={sum(curated_after.values())}")
    print(f"blocked_total={sum(report.blocked_counts.values())}")
    ok = raw_before == raw_after and not report.blocked_counts
    print("RESULT=" + ("PASS" if ok else "REVIEW"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
