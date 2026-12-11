"""Strictly read-only pre-validation for the academic Olist pipeline."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import tracemalloc
from time import perf_counter
from typing import Any

import psycopg
from psycopg import sql

from src.academic_pipeline import AcademicPipeline, CURATED_MAPPINGS
from src.ingestion.manifest import CSV_SPECS
from src.promotion_runner import ALLOWED_WARNING_CODES
from src.transformation import UnresolvedTransformationPolicy, transform_record


@dataclass
class TablePreflight:
    raw_count: int = 0
    status_counts: Counter[str] = field(default_factory=Counter)
    validation_code_counts: Counter[str] = field(default_factory=Counter)
    unresolved_policy_count: int = 0
    eligible_count: int = 0
    blocked_counts: Counter[str] = field(default_factory=Counter)
    current_staging_count: int = 0
    current_curated_count: int = 0
    estimated_staging_inserts: int | None = None
    estimated_curated_upserts: int | None = None
    estimated_curated_distinct_rows: int | None = None


@dataclass
class AcademicPreflightReport:
    database: str
    database_user: str
    client_host: str
    client_port: int
    server_address: str | None
    server_port: int | None
    postgres_version: str
    transaction_read_only: bool
    batch_size: int
    batches_read: int
    elapsed_seconds: float
    tables: dict[str, TablePreflight]
    curated_blocked_counts: Counter[str]
    category_without_translation_count: int
    staging_origin_overlap: dict[str, int]
    unresolved_policy_codes: Counter[str]
    peak_traced_python_bytes: int


@dataclass
class _Candidates:
    customers: set[str] = field(default_factory=set)
    sellers: set[str] = field(default_factory=set)
    products: set[str] = field(default_factory=set)
    product_categories: set[str] = field(default_factory=set)
    translations: set[str] = field(default_factory=set)
    orders: list[tuple[str, str]] = field(default_factory=list)
    items: list[tuple[str, int, str, str]] = field(default_factory=list)
    payments: list[tuple[str, int]] = field(default_factory=list)
    reviews: list[tuple[str, str]] = field(default_factory=list)


def _table_count(connection: psycopg.Connection, schema: str, table: str) -> int:
    return int(connection.execute(
        sql.SQL("SELECT count(*) FROM {}.{}").format(
            sql.Identifier(schema), sql.Identifier(table)
        )
    ).fetchone()[0])


def _validate_base_schema(connection: psycopg.Connection) -> None:
    missing: list[str] = []
    for spec in CSV_SPECS:
        expected = {
            "source_file_id", "source_row_number", "ingested_at", *spec.columns,
        }
        if not connection.execute(
            "SELECT to_regclass(%s)", (f"raw.{spec.table_name}",)
        ).fetchone()[0]:
            missing.append(f"raw.{spec.table_name}")
        actual = {
            row[0] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='raw' AND table_name=%s", (spec.table_name,)
            ).fetchall()
        }
        if not expected.issubset(actual):
            missing.append(f"colunas RAW incompatíveis: {spec.table_name}")

        stage_expected = {
            "source_file_id", "source_row_number", "validation_status",
            "validation_errors", "validated_at", *spec.columns,
        }
        if not connection.execute(
            "SELECT to_regclass(%s)", (f"staging.{spec.table_name}",)
        ).fetchone()[0]:
            missing.append(f"staging.{spec.table_name}")
        stage_actual = {
            row[0] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='staging' AND table_name=%s", (spec.table_name,)
            ).fetchall()
        }
        if not stage_expected.issubset(stage_actual):
            missing.append(f"colunas STAGING incompatíveis: {spec.table_name}")

    curated_tables = (
        "customers", "geolocation", "order_items", "order_payments",
        "order_reviews", "orders", "products", "sellers", "product_categories",
    )
    curated_columns = {
        target: set(columns)
        for target, columns, _, _ in CURATED_MAPPINGS.values()
    }
    curated_columns["product_categories"] = {
        "product_category_name", "product_category_name_english",
        "translation_source_file_id", "translation_source_row_number",
    }
    for table in curated_tables:
        if not connection.execute(
            "SELECT to_regclass(%s)", (f"curated.{table}",)
        ).fetchone()[0]:
            missing.append(f"curated.{table}")
            continue
        actual = {
            row[0] for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema='curated' AND table_name=%s", (table,)
            ).fetchall()
        }
        if not curated_columns[table].issubset(actual):
            missing.append(f"colunas CURATED incompatíveis: {table}")
    if missing:
        raise RuntimeError("Schema incompatível: " + "; ".join(missing))


def _staging_key_overlap(connection: psycopg.Connection, table: str) -> int:
    return int(connection.execute(
        sql.SQL("""SELECT count(*) FROM raw.{} r
                    JOIN staging.{} s USING (source_file_id,source_row_number)""").format(
            sql.Identifier(table), sql.Identifier(table)
        )
    ).fetchone()[0])


def _stage_row_dict(spec, row: tuple[Any, ...]) -> dict[str, Any]:
    return dict(zip(spec.columns, row[2:], strict=True))


def _read_raw_batches(connection: psycopg.Connection, spec, batch_size: int):
    columns = sql.SQL(",").join(sql.Identifier(name) for name in spec.columns)
    query = sql.SQL(
        "SELECT source_file_id,source_row_number,{} FROM raw.{} "
        "WHERE (source_file_id,source_row_number)>(%s,%s) "
        "ORDER BY source_file_id,source_row_number LIMIT %s"
    ).format(columns, sql.Identifier(spec.table_name))
    last_file_id = last_row_number = 0
    while True:
        rows = connection.execute(
            query, (last_file_id, last_row_number, batch_size)
        ).fetchall()
        if not rows:
            break
        yield rows
        last_file_id, last_row_number = int(rows[-1][0]), int(rows[-1][1])


def _collect_candidates(
    table_name: str,
    status: str,
    values: dict[str, Any],
    candidates: _Candidates,
) -> None:
    if table_name == "olist_customers_dataset":
        candidates.customers.add(values["customer_id"])
    elif table_name == "olist_sellers_dataset":
        candidates.sellers.add(values["seller_id"])
    elif table_name == "olist_products_dataset":
        candidates.products.add(values["product_id"])
        category = values.get("product_category_name")
        if category:
            candidates.product_categories.add(category)
    elif table_name == "olist_orders_dataset":
        candidates.orders.append((values["order_id"], values["customer_id"]))
    elif table_name == "olist_order_items_dataset":
        candidates.items.append((
            values["order_id"], values["order_item_id"],
            values["product_id"], values["seller_id"],
        ))
    elif table_name == "olist_order_payments_dataset":
        candidates.payments.append((values["order_id"], values["payment_sequential"]))
    elif table_name == "olist_order_reviews_dataset":
        candidates.reviews.append((values["review_id"], values["order_id"]))
    elif table_name == "product_category_name_translation":
        category = values.get("product_category_name")
        if category:
            candidates.translations.add(category)


def _count_unique(keys: list[tuple[Any, ...]]) -> tuple[int, int]:
    unique = set(keys)
    return len(unique), len(keys) - len(unique)


def _reconcile_curated(
    candidates: _Candidates,
    report_tables: dict[str, TablePreflight],
    blocked: Counter[str],
) -> int:
    customer_ids = candidates.customers
    seller_ids = candidates.sellers
    product_ids = candidates.products
    categories = candidates.product_categories | candidates.translations

    valid_orders: list[str] = []
    for order_id, customer_id in candidates.orders:
        if customer_id not in customer_ids:
            blocked["olist_orders_dataset:missing_customer"] += 1
        else:
            valid_orders.append(order_id)
    order_ids = set(valid_orders)

    valid_items: list[tuple[str, int]] = []
    for order_id, item_id, product_id, seller_id_ref in candidates.items:
        reason = (
            "missing_order" if order_id not in order_ids else
            "missing_product" if product_id not in product_ids else
            "missing_seller" if seller_id_ref not in seller_ids else None
        )
        if reason:
            blocked[f"olist_order_items_dataset:{reason}"] += 1
        else:
            valid_items.append((order_id, item_id))

    valid_payments: list[tuple[str, int]] = []
    for order_id, sequence in candidates.payments:
        if order_id not in order_ids:
            blocked["olist_order_payments_dataset:missing_order"] += 1
        else:
            valid_payments.append((order_id, sequence))

    valid_reviews: list[tuple[str, str]] = []
    for review_id, order_id in candidates.reviews:
        if order_id not in order_ids:
            blocked["olist_order_reviews_dataset:missing_order"] += 1
        else:
            valid_reviews.append((review_id, order_id))

    for source, keys in (
        ("olist_customers_dataset", [(key,) for key in customer_ids]),
        ("olist_sellers_dataset", [(key,) for key in seller_ids]),
        ("olist_products_dataset", [(key,) for key in product_ids]),
        ("olist_orders_dataset", [(key,) for key in valid_orders]),
        ("olist_order_items_dataset", valid_items),
        ("olist_order_payments_dataset", valid_payments),
        ("olist_order_reviews_dataset", valid_reviews),
    ):
        distinct_count, _ = _count_unique(keys)
        report_tables[source].estimated_curated_distinct_rows = distinct_count

    report_tables["product_category_name_translation"].estimated_curated_distinct_rows = len(categories)
    report_tables["olist_geolocation_dataset"].estimated_curated_distinct_rows = (
        report_tables["olist_geolocation_dataset"].eligible_count
    )
    return len(categories - candidates.translations)


def run_academic_preflight(
    connection: psycopg.Connection,
    *,
    batch_size: int = 2_000,
) -> AcademicPreflightReport:
    """Read and classify RAW inside one repeatable, enforced read-only transaction.

    Every SQL statement in this function is SELECT or transaction configuration;
    this function intentionally never calls AcademicPipeline's writing methods.
    """
    if batch_size < 1:
        raise ValueError("batch_size deve ser positivo.")
    if connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise RuntimeError("A conexão precisa estar sem transação ativa.")
    client_host = str(connection.info.host or "")
    if client_host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("Pré-validação aceita somente conexão por loopback local.")

    started = perf_counter()
    tracemalloc.start()
    try:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            identity = connection.execute(
                """SELECT current_database(),current_user,inet_server_addr()::text,
                          inet_server_port(),version(),current_setting('transaction_read_only')"""
            ).fetchone()
            if identity[0] != "olist_db" or identity[5] != "on":
                raise RuntimeError("Pré-validação requer o banco olist_db em modo READ ONLY.")
            _validate_base_schema(connection)

            tables = {spec.table_name: TablePreflight() for spec in CSV_SPECS}
            staging_counts = {
                spec.table_name: _table_count(connection, "staging", spec.table_name)
                for spec in CSV_SPECS
            }
            curated_names = (
                "customers", "geolocation", "order_items", "order_payments",
                "order_reviews", "orders", "products", "sellers", "product_categories",
            )
            curated_counts = {
                name: _table_count(connection, "curated", name) for name in curated_names
            }
            overlaps = {
                spec.table_name: _staging_key_overlap(connection, spec.table_name)
                for spec in CSV_SPECS
            }

            candidates = _Candidates()
            unresolved_codes: Counter[str] = Counter()
            batches_read = 0
            for spec in CSV_SPECS:
                stats = tables[spec.table_name]
                for rows in _read_raw_batches(connection, spec, batch_size):
                    batches_read += 1
                    for row in rows:
                        stats.raw_count += 1
                        file_id, row_number = int(row[0]), int(row[1])
                        try:
                            record = transform_record(
                                spec.table_name, _stage_row_dict(spec, row), file_id, row_number
                            )
                        except UnresolvedTransformationPolicy as exc:
                            stats.unresolved_policy_count += 1
                            stats.blocked_counts[f"unresolved_policy:{exc.policy}"] += 1
                            unresolved_codes[f"{spec.table_name}:{exc.column}:{exc.policy}"] += 1
                            continue

                        stats.status_counts[record.validation_status] += 1
                        for issue in record.validation_errors:
                            stats.validation_code_counts[issue.code] += 1
                        reason = AcademicPipeline._eligibility_reason(
                            {
                                "validation_status": record.validation_status,
                                "validation_errors": [issue.as_dict()
                                                      for issue in record.validation_errors],
                            },
                            ALLOWED_WARNING_CODES.get(spec.table_name, ()),
                        )
                        if reason:
                            stats.blocked_counts[reason] += 1
                            continue
                        stats.eligible_count += 1
                        _collect_candidates(
                            spec.table_name, record.validation_status,
                            record.values, candidates,
                        )
                stats.current_staging_count = staging_counts[spec.table_name]
                if stats.unresolved_policy_count == 0:
                    stats.estimated_staging_inserts = max(
                        stats.raw_count - overlaps[spec.table_name], 0
                    )

            curated_blocked: Counter[str] = Counter()
            category_without_translation = _reconcile_curated(
                candidates, tables, curated_blocked
            )
            for source_table, target in {
                "olist_customers_dataset": "customers",
                "olist_geolocation_dataset": "geolocation",
                "olist_order_items_dataset": "order_items",
                "olist_order_payments_dataset": "order_payments",
                "olist_order_reviews_dataset": "order_reviews",
                "olist_orders_dataset": "orders",
                "olist_products_dataset": "products",
                "olist_sellers_dataset": "sellers",
                "product_category_name_translation": "product_categories",
            }.items():
                stats = tables[source_table]
                stats.current_curated_count = curated_counts[target]
                stats.estimated_curated_upserts = stats.estimated_curated_distinct_rows

            _, peak_bytes = tracemalloc.get_traced_memory()
            if connection.execute(
                "SELECT current_setting('transaction_read_only')"
            ).fetchone()[0] != "on":
                raise RuntimeError("A sessão deixou de estar em modo READ ONLY.")

        return AcademicPreflightReport(
            database=str(identity[0]), database_user=str(identity[1]),
            client_host=client_host, client_port=int(connection.info.port),
            server_address=identity[2], server_port=identity[3],
            postgres_version=str(identity[4]), transaction_read_only=True,
            batch_size=batch_size, batches_read=batches_read,
            elapsed_seconds=perf_counter() - started, tables=tables,
            curated_blocked_counts=curated_blocked,
            category_without_translation_count=category_without_translation,
            staging_origin_overlap=overlaps,
            unresolved_policy_codes=unresolved_codes,
            peak_traced_python_bytes=peak_bytes,
        )
    finally:
        tracemalloc.stop()

