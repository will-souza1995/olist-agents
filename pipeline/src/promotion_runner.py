"""Promote a completed RAW-to-STAGING run into a versioned CURATED release.

This module accepts an injected PostgreSQL connection. It never reads the
Olist archive, opens a connection, or activates a release. Each destination
table and its audit checkpoint are committed in one transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Mapping, Protocol, Sequence

import psycopg
from psycopg import sql

from src.ingestion.manifest import CSV_SPECS
from src.transformation_runner import fingerprint_files


_PROMOTION_LOCK_NAMESPACE = "olist-staging-to-curated"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PROMOTION_FINGERPRINT_PATHS = (
    Path("src/promotion_runner.py"),
    Path("src/ingestion/manifest.py"),
    Path("database/README.md"),
    Path("database/sql/004_curated_tables.sql"),
    Path("database/sql/006_staging_transform_audit.sql"),
    Path("database/sql/007_promotion_release_control.sql"),
    Path("database/sql/008_staging_run_versioning.sql"),
    Path("database/sql/009_curated_promotion_versioning.sql"),
    Path("database/sql/010_release_activation_views.sql"),
    Path("docs/data-quality/mission-017-staging-data-contract.md"),
    Path("docs/data-quality/mission-032a-hardening-report.md"),
    Path("docs/data-quality/mission-032b-report.md"),
    Path("docs/data-quality/mission-032c-report.md"),
)

ALLOWED_WARNING_CODES: dict[str, tuple[str, ...]] = {
    "olist_orders_dataset": (
        "invalid_temporal_sequence",
        "unexpected_missing_delivered_timestamp",
    ),
    "olist_geolocation_dataset": ("outside_expected_geography",),
}


@dataclass(frozen=True)
class PromotionTarget:
    source_table: str
    curated_table: str
    dependencies: tuple[str, ...] = ()


# Parent tables precede their dependants. Product categories intentionally
# precede products, and orders precede items, payments, and reviews.
PROMOTION_TARGETS: tuple[PromotionTarget, ...] = (
    PromotionTarget("olist_customers_dataset", "customers"),
    PromotionTarget("olist_sellers_dataset", "sellers"),
    PromotionTarget("product_category_name_translation", "product_categories"),
    PromotionTarget("olist_products_dataset", "products", ("product_categories",)),
    PromotionTarget("olist_orders_dataset", "orders", ("customers",)),
    PromotionTarget("olist_order_items_dataset", "order_items", ("orders", "products", "sellers")),
    PromotionTarget("olist_order_payments_dataset", "order_payments", ("orders",)),
    PromotionTarget("olist_order_reviews_dataset", "order_reviews", ("orders",)),
    PromotionTarget("olist_geolocation_dataset", "geolocation"),
)
TARGET_BY_SOURCE = {target.source_table: target for target in PROMOTION_TARGETS}


class PromotionError(RuntimeError):
    """Safe, sanitized error raised when a promotion cannot proceed."""


class PromotionPreconditionError(PromotionError):
    """RAW/STAGING lineage is incomplete, inconsistent, or not complete."""


class PromotionConsistencyError(PromotionError):
    """Persisted promotion checkpoints or counts do not reconcile."""


class PromotionInfrastructureError(PromotionError):
    """The database connection failed during a promotion."""


class PromotionReleaseError(PromotionError):
    """The completed promotion could not be validated as a release."""


@dataclass(frozen=True)
class TableCounts:
    source: int
    eligible: int
    ineligible: int


@dataclass(frozen=True)
class PromotionLineage:
    transform_run_id: int
    raw_import_run_id: int
    archive_sha256: str
    source_record_count: int
    table_counts: Mapping[str, TableCounts]


@dataclass(frozen=True)
class PromotionTableResult:
    source_table: str
    curated_table: str
    status: str
    source_count: int
    eligible_count: int
    promoted_count: int
    not_promoted_count: int
    ineligible_count: int
    error_code: str | None


@dataclass(frozen=True)
class PromotionResult:
    status: str
    already_succeeded: bool
    transform_run_id: int
    raw_import_run_id: int
    promotion_run_id: int
    release_id: int | None
    completed_table_count: int
    tables: tuple[PromotionTableResult, ...]
    error_code: str | None = None


class PromotionStore(Protocol):
    connection: psycopg.Connection

    def transaction(self): ...
    def acquire_lock(self, transform_run_id: int) -> None: ...
    def release_lock(self, transform_run_id: int) -> None: ...
    def load_lineage(self, transform_run_id: int) -> PromotionLineage: ...
    def create_or_resume(self, lineage: PromotionLineage, fingerprint: str) -> tuple[int, str]: ...
    def get_table_audit(self, promotion_run_id: int, source_table: str): ...
    def begin_table(self, promotion_run_id: int, source_table: str, counts: TableCounts) -> None: ...
    def insert_table(self, promotion_run_id: int, transform_run_id: int,
                     source_table: str, warning_codes: Sequence[str]) -> int: ...
    def finish_table(self, promotion_run_id: int, source_table: str, promoted_count: int) -> None: ...
    def fail_table(self, promotion_run_id: int, source_table: str, counts: TableCounts,
                   warning_codes: Sequence[str], error_code: str) -> None: ...
    def mark_run_failed(self, promotion_run_id: int, error_code: str) -> None: ...
    def complete_run(self, promotion_run_id: int) -> None: ...
    def verify_completed_table(self, promotion_run_id: int, source_table: str,
                               counts: TableCounts) -> None: ...
    def create_or_validate_release(self, lineage: PromotionLineage, promotion_run_id: int) -> int: ...
    def table_results(self, promotion_run_id: int) -> tuple[PromotionTableResult, ...]: ...
    def run_state(self, promotion_run_id: int): ...


def compute_model_fingerprint(root: Path) -> str:
    """Hash the exact local promotion code, approved rules, and CURATED DDL."""
    return fingerprint_files(root, PROMOTION_FINGERPRINT_PATHS)


def is_warning_eligible(errors: Sequence[Mapping[str, object]], allowed_codes: Sequence[str]) -> bool:
    """Require a nonempty list containing only explicitly allowed warnings."""
    if not errors:
        return False
    allowed = set(allowed_codes)
    return all(
        issue.get("severity") == "warning"
        and isinstance(issue.get("code"), str)
        and issue["code"] in allowed
        for issue in errors
    )


def is_status_eligible(status: str, errors: Sequence[Mapping[str, object]],
                       allowed_codes: Sequence[str]) -> bool:
    """Pure status policy shared by the tests and the SQL implementation."""
    if status == "valid":
        return not errors
    if status == "warning":
        return is_warning_eligible(errors, allowed_codes)
    if status == "invalid":
        return False
    if status == "pending":
        raise PromotionPreconditionError("STAGING contém linhas pending; promoção recusada.")
    raise PromotionPreconditionError("STAGING contém um status desconhecido.")


def _eligible_predicate(alias: str = "s") -> str:
    return f"""(
        ({alias}.validation_status = 'valid' AND {alias}.validation_errors = '[]'::jsonb)
        OR
        ({alias}.validation_status = 'warning'
         AND jsonb_array_length({alias}.validation_errors) > 0
         AND NOT EXISTS (
             SELECT 1 FROM jsonb_array_elements({alias}.validation_errors) e
              WHERE e->>'severity' IS DISTINCT FROM 'warning'
                 OR e->>'code' IS NULL
                 OR NOT ((e->>'code') = ANY(%s))
         ))
    )"""


def _safe_error_code(exc: BaseException) -> str:
    if isinstance(exc, PromotionConsistencyError):
        return "promotion_reconciliation_failed"
    if isinstance(exc, (psycopg.IntegrityError,)):
        return "curated_constraint_violation"
    return "promotion_technical_error"


class PostgresPromotionStore:
    """PostgreSQL adapter for versioned promotion and release audit objects."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self.connection = connection

    def transaction(self):
        return self.connection.transaction()

    @staticmethod
    def _lock_key(transform_run_id: int) -> int:
        key_bytes = f"{_PROMOTION_LOCK_NAMESPACE}:{transform_run_id}".encode("ascii")
        return int.from_bytes(hashlib.sha256(key_bytes).digest()[:8], "big", signed=True)

    def acquire_lock(self, transform_run_id: int) -> None:
        self.connection.execute("SELECT pg_advisory_lock(%s)", (self._lock_key(transform_run_id),))

    def release_lock(self, transform_run_id: int) -> None:
        self.connection.execute("SELECT pg_advisory_unlock(%s)", (self._lock_key(transform_run_id),))

    def load_lineage(self, transform_run_id: int) -> PromotionLineage:
        transform = self.connection.execute(
            """SELECT raw_import_run_id, archive_sha256, run_status, expected_file_count,
                      source_record_count, processed_count, valid_count, warning_count,
                      invalid_count
                 FROM staging.transform_run WHERE transform_run_id=%s""",
            (transform_run_id,),
        ).fetchone()
        if transform is None:
            raise PromotionPreconditionError("Execução STAGING informada não existe.")
        raw_run_id, archive_sha, status, expected_files, expected_rows, processed, valid, warning, invalid = transform
        archive_sha = str(archive_sha).strip()
        if status != "succeeded":
            raise PromotionPreconditionError("Execução STAGING não está concluída com status succeeded.")
        if int(expected_files) != len(CSV_SPECS) or not _SHA256_RE.fullmatch(archive_sha):
            raise PromotionPreconditionError("Metadados da execução STAGING não correspondem ao contrato.")

        raw_run = self.connection.execute(
            """SELECT archive_sha256, run_status, expected_file_count,
                      source_record_count, loaded_record_count
                 FROM raw.import_run WHERE run_id=%s""",
            (raw_run_id,),
        ).fetchone()
        if raw_run is None:
            raise PromotionPreconditionError("Execução RAW vinculada não existe.")
        raw_sha, raw_status, raw_expected_files, raw_source_rows, raw_loaded_rows = raw_run
        if (str(raw_sha).strip() != archive_sha or raw_status != "succeeded"
                or int(raw_expected_files) != len(CSV_SPECS)
                or int(raw_source_rows) != int(expected_rows)):
            raise PromotionPreconditionError("Execução RAW e STAGING divergem em estado, checksum ou contagem.")

        import_files = self.connection.execute(
            """SELECT source_file_name, source_file_id, source_sha256, run_status,
                      source_record_count, loaded_record_count
                 FROM raw.import_file_run WHERE run_id=%s""",
            (raw_run_id,),
        ).fetchall()
        if len(import_files) != len(CSV_SPECS):
            raise PromotionPreconditionError("Auditoria RAW não contém exatamente os nove arquivos esperados.")
        import_by_name = {str(row[0]): row for row in import_files}
        if len(import_by_name) != len(import_files) or set(import_by_name) != {s.file_name for s in CSV_SPECS}:
            raise PromotionPreconditionError("Nomes de arquivo RAW divergem do manifesto aprovado.")
        stage_files = self.connection.execute(
            """SELECT source_file_id, source_file_name, source_sha256, target_table,
                      file_status, expected_count, processed_count, valid_count,
                      warning_count, invalid_count
                 FROM staging.transform_file_run WHERE transform_run_id=%s""",
            (transform_run_id,),
        ).fetchall()
        if len(stage_files) != len(CSV_SPECS):
            raise PromotionPreconditionError("Auditoria STAGING não contém exatamente nove arquivos.")
        stage_by_id = {int(row[0]): row for row in stage_files}
        if len(stage_by_id) != len(stage_files):
            raise PromotionPreconditionError("Auditoria STAGING possui source_file_id duplicado.")

        table_counts: dict[str, TableCounts] = {}
        seen_file_ids: set[int] = set()
        loaded_sum = 0
        source_sum = 0
        aggregate = {"processed": 0, "valid": 0, "warning": 0, "invalid": 0}
        for spec in CSV_SPECS:
            raw_file = import_by_name[spec.file_name]
            _, file_id, raw_file_sha, import_status, file_source_count, file_loaded_count = raw_file
            if file_id is None or int(file_id) <= 0 or int(file_id) in seen_file_ids:
                raise PromotionPreconditionError("source_file_id RAW ausente ou repetido.")
            file_id = int(file_id)
            seen_file_ids.add(file_id)
            file_sha = str(raw_file_sha).strip()
            file_source_count, file_loaded_count = int(file_source_count), int(file_loaded_count)
            if (import_status not in {"loaded", "skipped"}
                    or not _SHA256_RE.fullmatch(file_sha)
                    or file_source_count < 0
                    or (import_status == "loaded" and file_loaded_count != file_source_count)
                    or (import_status == "skipped" and file_loaded_count != 0)):
                raise PromotionPreconditionError("Estado, checksum ou contagem de arquivo RAW é inconsistente.")

            source_record = self.connection.execute(
                "SELECT source_sha256, source_record_count FROM raw.source_file WHERE source_file_id=%s",
                (file_id,),
            ).fetchone()
            if (source_record is None or str(source_record[0]).strip() != file_sha
                    or int(source_record[1]) != file_source_count):
                raise PromotionPreconditionError("Metadados de raw.source_file divergem da auditoria de importação.")
            raw_shape = self.connection.execute(
                sql.SQL("SELECT count(*), min(source_row_number), max(source_row_number), "
                        "count(DISTINCT source_row_number) FROM raw.{} WHERE source_file_id=%s")
                .format(sql.Identifier(spec.table_name)),
                (file_id,),
            ).fetchone()
            if not self._row_numbers_match(raw_shape, file_source_count):
                raise PromotionPreconditionError("Registros RAW possuem quantidade ou faixa de origem inconsistente.")

            stage_file = stage_by_id.get(file_id)
            if stage_file is None:
                raise PromotionPreconditionError("Arquivo RAW não possui auditoria correspondente em STAGING.")
            (_, stage_name, stage_sha, stage_target, file_status, file_expected,
             file_processed, file_valid, file_warning, file_invalid) = stage_file
            if (stage_name != spec.file_name or str(stage_sha).strip() != file_sha
                    or stage_target != spec.table_name or file_status != "succeeded"
                    or int(file_expected) != file_source_count
                    or int(file_processed) != file_source_count):
                raise PromotionPreconditionError("Auditoria de arquivo STAGING diverge da origem RAW.")
            stage_shape = self.connection.execute(
                sql.SQL("SELECT count(*), min(source_row_number), max(source_row_number), "
                        "count(DISTINCT source_row_number) FROM staging.{} "
                        "WHERE transform_run_id=%s AND source_file_id=%s")
                .format(sql.Identifier(spec.table_name)),
                (transform_run_id, file_id),
            ).fetchone()
            if not self._row_numbers_match(stage_shape, file_source_count):
                raise PromotionPreconditionError("STAGING não preserva todas as linhas lógicas RAW.")
            stage_status_counts = self.connection.execute(
                sql.SQL("SELECT validation_status, count(*) FROM staging.{} "
                        "WHERE transform_run_id=%s AND source_file_id=%s GROUP BY validation_status")
                .format(sql.Identifier(spec.table_name)),
                (transform_run_id, file_id),
            ).fetchall()
            counts = {str(name): int(count) for name, count in stage_status_counts}
            if any(name not in {"valid", "warning", "invalid", "pending"} for name in counts):
                raise PromotionPreconditionError("STAGING contém status desconhecido.")
            status_total = sum(counts.values())
            if counts.get("pending", 0) != 0:
                raise PromotionPreconditionError("STAGING contém linhas pending; promoção bloqueada.")
            valid_with_errors = self.connection.execute(
                sql.SQL("SELECT count(*) FROM staging.{} WHERE transform_run_id=%s "
                        "AND source_file_id=%s AND validation_status='valid' "
                        "AND validation_errors <> '[]'::jsonb")
                .format(sql.Identifier(spec.table_name)),
                (transform_run_id, file_id),
            ).fetchone()[0]
            if int(valid_with_errors) != 0:
                raise PromotionPreconditionError("Há linhas STAGING valid com erros registrados.")
            if (status_total != file_source_count
                    or status_total != int(file_valid) + int(file_warning) + int(file_invalid)
                    or int(file_processed) != status_total):
                raise PromotionPreconditionError("Status STAGING não reconcilia com a auditoria do arquivo.")

            batch_rows = self.connection.execute(
                """SELECT batch_number, source_row_start, source_row_end, expected_count,
                          processed_count, valid_count, warning_count, invalid_count, batch_status
                     FROM staging.transform_batch
                    WHERE transform_run_id=%s AND source_file_id=%s ORDER BY batch_number""",
                (transform_run_id, file_id),
            ).fetchall()
            self._validate_batches(batch_rows, file_source_count,
                                   {"valid": int(file_valid), "warning": int(file_warning),
                                    "invalid": int(file_invalid)})

            table_counts[spec.table_name] = self._count_target(
                transform_run_id, spec.table_name,
                ALLOWED_WARNING_CODES.get(spec.table_name, ()),
            )
            source_sum += file_source_count
            loaded_sum += file_loaded_count
            aggregate["processed"] += int(file_processed)
            aggregate["valid"] += int(file_valid)
            aggregate["warning"] += int(file_warning)
            aggregate["invalid"] += int(file_invalid)

        if (source_sum != int(raw_source_rows) or loaded_sum != int(raw_loaded_rows)
                or aggregate != {"processed": int(processed), "valid": int(valid),
                                 "warning": int(warning), "invalid": int(invalid)}
                or int(processed) != int(expected_rows)
                or int(processed) != int(valid) + int(warning) + int(invalid)):
            raise PromotionPreconditionError("Contagens globais RAW/STAGING não reconciliam.")
        table_counts["product_category_name_translation"] = self._count_categories(transform_run_id)
        return PromotionLineage(
            int(transform_run_id), int(raw_run_id), archive_sha, int(expected_rows), table_counts
        )

    @staticmethod
    def _row_numbers_match(row, expected: int) -> bool:
        count, first, last, distinct_count = row
        if int(count) != expected or int(distinct_count) != expected:
            return False
        if expected == 0:
            return first is None and last is None
        return int(first) == 1 and int(last) == expected

    @staticmethod
    def _validate_batches(rows, expected_count: int, expected_status_counts: Mapping[str, int]) -> None:
        if expected_count == 0:
            if rows:
                raise PromotionPreconditionError("Arquivo vazio possui checkpoints inesperados.")
            if any(expected_status_counts.values()):
                raise PromotionPreconditionError("Arquivo vazio possui contagens de status não nulas.")
            return
        if not rows:
            raise PromotionPreconditionError("Auditoria STAGING não possui checkpoints committed.")
        next_row = 1
        sums = {"processed": 0, "valid": 0, "warning": 0, "invalid": 0}
        for expected_batch, row in enumerate(rows, start=1):
            number, start, end, count, processed, valid, warning, invalid, status = row
            if (int(number) != expected_batch or status != "committed"
                    or int(start) != next_row or int(end) < int(start)
                    or int(count) != int(end) - int(start) + 1
                    or int(processed) != int(count)
                    or int(processed) != int(valid) + int(warning) + int(invalid)):
                raise PromotionPreconditionError("Checkpoints STAGING possuem lacunas ou contagens divergentes.")
            next_row = int(end) + 1
            sums["processed"] += int(processed)
            sums["valid"] += int(valid)
            sums["warning"] += int(warning)
            sums["invalid"] += int(invalid)
        if next_row != expected_count + 1 or sums["processed"] != expected_count:
            raise PromotionPreconditionError("Faixas committed não cobrem todas as linhas RAW.")
        if any(sums[name] != expected_status_counts[name] for name in ("valid", "warning", "invalid")):
            raise PromotionPreconditionError("Contagens dos checkpoints diferem do status STAGING.")

    def _count_target(self, transform_run_id: int, table: str,
                      allowed_codes: Sequence[str]) -> TableCounts:
        predicate = _eligible_predicate("s")
        row = self.connection.execute(
            sql.SQL(f"""SELECT count(*), count(*) FILTER (WHERE {predicate})
                           FROM staging.{{}} s WHERE s.transform_run_id=%s""")
            .format(sql.Identifier(table)),
            (list(allowed_codes), transform_run_id),
        ).fetchone()
        source, eligible = int(row[0]), int(row[1])
        return TableCounts(source, eligible, source - eligible)

    def _count_categories(self, transform_run_id: int) -> TableCounts:
        source = int(self.connection.execute(
            """SELECT count(*) FROM (
                   SELECT product_category_name FROM staging.olist_products_dataset
                    WHERE transform_run_id=%s AND product_category_name IS NOT NULL
                      AND product_category_name <> ''
                   UNION
                   SELECT product_category_name FROM staging.product_category_name_translation
                    WHERE transform_run_id=%s AND product_category_name IS NOT NULL
                      AND product_category_name <> ''
               ) keys""",
            (transform_run_id, transform_run_id),
        ).fetchone()[0])
        predicate = _eligible_predicate("s")
        eligible = int(self.connection.execute(
            sql.SQL(f"""SELECT count(*) FROM (
                   SELECT product_category_name FROM staging.olist_products_dataset s
                    WHERE s.transform_run_id=%s AND s.product_category_name IS NOT NULL
                      AND s.product_category_name <> '' AND s.validation_status='valid'
                      AND s.validation_errors='[]'::jsonb
                   UNION
                   SELECT product_category_name FROM staging.product_category_name_translation s
                    WHERE s.transform_run_id=%s AND s.product_category_name IS NOT NULL
                      AND s.product_category_name <> '' AND {predicate}
               ) keys"""),
            (transform_run_id, transform_run_id, []),
        ).fetchone()[0])
        return TableCounts(source, eligible, source - eligible)

    def create_or_resume(self, lineage: PromotionLineage, fingerprint: str) -> tuple[int, str]:
        existing = self.connection.execute(
            """SELECT promotion_run_id, promotion_status FROM curated.promotion_run
                WHERE transform_run_id=%s AND curated_model_fingerprint=%s FOR UPDATE""",
            (lineage.transform_run_id, fingerprint),
        ).fetchone()
        if existing is None:
            promotion_id = int(self.connection.execute(
                """INSERT INTO curated.promotion_run
                       (transform_run_id, raw_import_run_id, curated_model_fingerprint, promotion_status)
                   VALUES (%s,%s,%s,'running') RETURNING promotion_run_id""",
                (lineage.transform_run_id, lineage.raw_import_run_id, fingerprint),
            ).fetchone()[0])
            with self.connection.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO curated.promotion_table_run
                           (promotion_run_id,target_table,allowed_warning_codes,table_status)
                       VALUES (%s,%s,%s,'pending')""",
                    [(promotion_id, target.source_table,
                      list(ALLOWED_WARNING_CODES.get(target.source_table, ())))
                     for target in PROMOTION_TARGETS],
                )
            return promotion_id, "running"

        promotion_id, status = int(existing[0]), str(existing[1])
        if status == "succeeded":
            return promotion_id, status
        audits = self.connection.execute(
            "SELECT count(*) FROM curated.promotion_table_run WHERE promotion_run_id=%s",
            (promotion_id,),
        ).fetchone()[0]
        if int(audits) != len(PROMOTION_TARGETS):
            raise PromotionConsistencyError("Execução anterior não possui as nove auditorias de destino.")
        completed = int(self.connection.execute(
            "SELECT count(*) FROM curated.promotion_table_run WHERE promotion_run_id=%s AND table_status='succeeded'",
            (promotion_id,),
        ).fetchone()[0])
        self.connection.execute(
            """UPDATE curated.promotion_run
                  SET promotion_status='running', completed_table_count=%s,
                      finished_at=NULL, error_code=NULL
                WHERE promotion_run_id=%s""",
            (completed, promotion_id),
        )
        return promotion_id, "running"

    def get_table_audit(self, promotion_run_id: int, source_table: str):
        return self.connection.execute(
            """SELECT source_count,eligible_count,promoted_count,not_promoted_count,
                      ineligible_count,table_status,error_code,allowed_warning_codes
                 FROM curated.promotion_table_run
                WHERE promotion_run_id=%s AND target_table=%s""",
            (promotion_run_id, source_table),
        ).fetchone()

    def begin_table(self, promotion_run_id: int, source_table: str, counts: TableCounts) -> None:
        self.connection.execute(
            """UPDATE curated.promotion_table_run
                  SET source_count=%s,eligible_count=%s,promoted_count=0,
                      not_promoted_count=%s,ineligible_count=%s,table_status='running',
                      started_at=CURRENT_TIMESTAMP,completed_at=NULL,error_code=NULL
                WHERE promotion_run_id=%s AND target_table=%s""",
            (counts.source, counts.eligible, counts.eligible, counts.ineligible,
             promotion_run_id, source_table),
        )

    def insert_table(self, promotion_run_id: int, transform_run_id: int,
                     source_table: str, warning_codes: Sequence[str]) -> int:
        if source_table == "product_category_name_translation":
            return self._insert_categories(promotion_run_id, transform_run_id, warning_codes)
        query = _curated_insert_sql(source_table)
        cursor = self.connection.execute(
            query,
            (promotion_run_id, transform_run_id, list(warning_codes)),
        )
        return int(cursor.rowcount)

    def _insert_categories(self, promotion_run_id: int, transform_run_id: int,
                           warning_codes: Sequence[str]) -> int:
        predicate = _eligible_predicate("s")
        query = sql.SQL(f"""WITH eligible_categories AS (
                SELECT product_category_name FROM staging.olist_products_dataset p
                 WHERE p.transform_run_id=%s AND p.product_category_name IS NOT NULL
                   AND p.product_category_name <> '' AND p.validation_status='valid'
                   AND p.validation_errors='[]'::jsonb
                UNION
                SELECT product_category_name FROM staging.product_category_name_translation s
                 WHERE s.transform_run_id=%s AND s.product_category_name IS NOT NULL
                   AND s.product_category_name <> '' AND {predicate}
            )
            INSERT INTO curated.product_categories
                (promotion_run_id,transform_run_id,product_category_name,
                 product_category_name_english,translation_source_file_id,
                 translation_source_row_number)
            SELECT %s,%s,k.product_category_name,t.product_category_name_english,
                   t.source_file_id,t.source_row_number
              FROM eligible_categories k
              LEFT JOIN LATERAL (
                  SELECT s.product_category_name_english,s.source_file_id,s.source_row_number
                    FROM staging.product_category_name_translation s
                   WHERE s.transform_run_id=%s
                     AND s.product_category_name=k.product_category_name
                     AND {predicate}
                   ORDER BY s.source_file_id,s.source_row_number
                   LIMIT 1
              ) t ON TRUE
             ORDER BY k.product_category_name""")
        cursor = self.connection.execute(
            query,
            (transform_run_id, transform_run_id, list(warning_codes),
             promotion_run_id, transform_run_id, transform_run_id,
             list(warning_codes)),
        )
        return int(cursor.rowcount)

    def finish_table(self, promotion_run_id: int, source_table: str, promoted_count: int) -> None:
        self.connection.execute(
            """UPDATE curated.promotion_table_run
                  SET promoted_count=%s,not_promoted_count=0,table_status='succeeded',
                      completed_at=CURRENT_TIMESTAMP,error_code=NULL
                WHERE promotion_run_id=%s AND target_table=%s""",
            (promoted_count, promotion_run_id, source_table),
        )
        self.connection.execute(
            """UPDATE curated.promotion_run
                  SET completed_table_count=(SELECT count(*) FROM curated.promotion_table_run
                       WHERE promotion_run_id=%s AND table_status='succeeded')
                WHERE promotion_run_id=%s""",
            (promotion_run_id, promotion_run_id),
        )

    def fail_table(self, promotion_run_id: int, source_table: str, counts: TableCounts,
                   warning_codes: Sequence[str], error_code: str) -> None:
        current = self.get_table_audit(promotion_run_id, source_table)
        if current is not None and current[5] == "succeeded":
            return
        self.connection.execute(
            """UPDATE curated.promotion_table_run
                  SET source_count=%s,eligible_count=%s,promoted_count=0,
                      not_promoted_count=%s,ineligible_count=%s,allowed_warning_codes=%s,
                      table_status='failed',completed_at=CURRENT_TIMESTAMP,error_code=%s
                WHERE promotion_run_id=%s AND target_table=%s""",
            (counts.source, counts.eligible, counts.eligible, counts.ineligible,
             list(warning_codes), error_code, promotion_run_id, source_table),
        )

    def mark_run_failed(self, promotion_run_id: int, error_code: str) -> None:
        completed = int(self.connection.execute(
            "SELECT count(*) FROM curated.promotion_table_run WHERE promotion_run_id=%s AND table_status='succeeded'",
            (promotion_run_id,),
        ).fetchone()[0])
        self.connection.execute(
            """UPDATE curated.promotion_run
                  SET promotion_status=%s,completed_table_count=%s,
                      finished_at=CURRENT_TIMESTAMP,error_code=%s
                WHERE promotion_run_id=%s""",
            ("partial" if completed else "failed", completed, error_code, promotion_run_id),
        )

    def complete_run(self, promotion_run_id: int) -> None:
        count = int(self.connection.execute(
            "SELECT count(*) FROM curated.promotion_table_run WHERE promotion_run_id=%s AND table_status='succeeded'",
            (promotion_run_id,),
        ).fetchone()[0])
        if count != len(PROMOTION_TARGETS):
            raise PromotionConsistencyError("Promoção não possui nove destinos succeeded.")
        self.connection.execute(
            """UPDATE curated.promotion_run
                  SET promotion_status='succeeded',completed_table_count=%s,
                      finished_at=CURRENT_TIMESTAMP,error_code=NULL
                WHERE promotion_run_id=%s""",
            (count, promotion_run_id),
        )

    def verify_completed_table(self, promotion_run_id: int, source_table: str,
                               counts: TableCounts) -> None:
        audit = self.get_table_audit(promotion_run_id, source_table)
        if audit is None or audit[5] != "succeeded":
            raise PromotionConsistencyError("Destino marcado succeeded não possui auditoria concluída.")
        if (int(audit[0]), int(audit[1]), int(audit[2]), int(audit[3]), int(audit[4])) != (
            counts.source, counts.eligible, counts.eligible, 0, counts.ineligible
        ):
            raise PromotionConsistencyError("Auditoria concluída diverge dos status STAGING atuais.")
        target = TARGET_BY_SOURCE[source_table]
        actual = int(self.connection.execute(
            sql.SQL("SELECT count(*) FROM curated.{} WHERE promotion_run_id=%s")
            .format(sql.Identifier(target.curated_table)),
            (promotion_run_id,),
        ).fetchone()[0])
        if actual != counts.eligible:
            raise PromotionConsistencyError("CURATED não reconcilia com a auditoria do destino.")

    def verify_succeeded_promotion(self, promotion_run_id: int,
                                   lineage: PromotionLineage) -> None:
        audits = self.connection.execute(
            "SELECT count(*) FROM curated.promotion_table_run WHERE promotion_run_id=%s AND table_status='succeeded'",
            (promotion_run_id,),
        ).fetchone()[0]
        if int(audits) != len(PROMOTION_TARGETS):
            raise PromotionConsistencyError("Promoção succeeded não possui nove auditorias completas.")
        for target in PROMOTION_TARGETS:
            self.verify_completed_table(promotion_run_id, target.source_table,
                                        lineage.table_counts[target.source_table])

    def create_or_validate_release(self, lineage: PromotionLineage, promotion_run_id: int) -> int:
        found = self.connection.execute(
            """SELECT release_id,release_status FROM curated.dataset_release
                WHERE dataset_key='olist' AND raw_import_run_id=%s
                  AND transform_run_id=%s AND promotion_run_id=%s""",
            (lineage.raw_import_run_id, lineage.transform_run_id, promotion_run_id),
        ).fetchone()
        if found is None:
            release_id = int(self.connection.execute(
                """INSERT INTO curated.dataset_release
                       (dataset_key,raw_import_run_id,transform_run_id,promotion_run_id)
                   VALUES ('olist',%s,%s,%s) RETURNING release_id""",
                (lineage.raw_import_run_id, lineage.transform_run_id, promotion_run_id),
            ).fetchone()[0])
            status = "candidate"
        else:
            release_id, status = int(found[0]), str(found[1])
        if status == "candidate":
            self.connection.execute("SELECT curated.validate_release(%s)", (release_id,))
        elif status != "validated":
            raise PromotionReleaseError("Release existente não está em estado candidato ou validado.")
        return release_id

    def table_results(self, promotion_run_id: int) -> tuple[PromotionTableResult, ...]:
        rows = self.connection.execute(
            """SELECT target_table,source_count,eligible_count,promoted_count,
                      not_promoted_count,ineligible_count,table_status,error_code
                 FROM curated.promotion_table_run WHERE promotion_run_id=%s""",
            (promotion_run_id,),
        ).fetchall()
        by_source = {str(row[0]): row for row in rows}
        return tuple(
            PromotionTableResult(
                target.source_table, target.curated_table,
                str(by_source[target.source_table][6]),
                int(by_source[target.source_table][1]), int(by_source[target.source_table][2]),
                int(by_source[target.source_table][3]), int(by_source[target.source_table][4]),
                int(by_source[target.source_table][5]), by_source[target.source_table][7],
            )
            for target in PROMOTION_TARGETS if target.source_table in by_source
        )

    def run_state(self, promotion_run_id: int):
        return self.connection.execute(
            "SELECT promotion_status,completed_table_count,error_code FROM curated.promotion_run WHERE promotion_run_id=%s",
            (promotion_run_id,),
        ).fetchone()


def _curated_insert_sql(source_table: str) -> sql.Composed:
    mapping: dict[str, tuple[str, tuple[str, ...]]] = {
        "olist_customers_dataset": ("customers", (
            "customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city",
            "customer_state", "source_file_id", "source_row_number",
        )),
        "olist_sellers_dataset": ("sellers", (
            "seller_id", "seller_zip_code_prefix", "seller_city", "seller_state",
            "source_file_id", "source_row_number",
        )),
        "olist_products_dataset": ("products", (
            "product_id", "product_category_name", "product_name_length",
            "product_description_length", "product_photos_qty", "product_weight_g",
            "product_length_cm", "product_height_cm", "product_width_cm",
            "source_file_id", "source_row_number",
        )),
        "olist_orders_dataset": ("orders", (
            "order_id", "customer_id", "order_status", "order_purchase_timestamp",
            "order_approved_at", "order_delivered_carrier_date",
            "order_delivered_customer_date", "order_estimated_delivery_date",
            "source_file_id", "source_row_number",
        )),
        "olist_order_items_dataset": ("order_items", (
            "order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date",
            "price", "freight_value", "source_file_id", "source_row_number",
        )),
        "olist_order_payments_dataset": ("order_payments", (
            "order_id", "payment_sequential", "payment_type", "payment_installments",
            "payment_value", "source_file_id", "source_row_number",
        )),
        "olist_order_reviews_dataset": ("order_reviews", (
            "review_id", "order_id", "review_score", "review_comment_title",
            "review_comment_message", "review_creation_date", "review_answer_timestamp",
            "source_file_id", "source_row_number",
        )),
        "olist_geolocation_dataset": ("geolocation", (
            "source_file_id", "source_row_number", "geolocation_zip_code_prefix",
            "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state",
        )),
    }
    if source_table not in mapping:
        raise PromotionPreconditionError("Tabela fora do mapeamento de promoção aprovado.")
    curated_table, curated_columns = mapping[source_table]
    source_columns = tuple(
        "product_name_lenght" if column == "product_name_length" else
        "product_description_lenght" if column == "product_description_length" else column
        for column in curated_columns
    )
    identifiers = sql.SQL(",").join(sql.Identifier(name) for name in curated_columns)
    selected = sql.SQL(",").join(
        [sql.Placeholder(), sql.Identifier("s", "transform_run_id")]
        + [sql.Identifier("s", name) for name in source_columns]
    )
    predicate = sql.SQL(_eligible_predicate("s"))
    return sql.SQL("""INSERT INTO curated.{} (promotion_run_id,transform_run_id,{})
                      SELECT {} FROM staging.{} s
                       WHERE s.transform_run_id=%s AND {}
                       ORDER BY s.source_file_id,s.source_row_number""").format(
        sql.Identifier(curated_table), identifiers, selected,
        sql.Identifier(source_table), predicate,
    )


class StagingToCuratedOrchestrator:
    def __init__(self, store: PromotionStore, *, root: Path) -> None:
        self.store = store
        self.root = root.resolve()

    def run(self, transform_run_id: int) -> PromotionResult:
        if transform_run_id <= 0:
            raise ValueError("transform_run_id deve ser positivo.")
        fingerprint = compute_model_fingerprint(self.root)
        locked = False
        try:
            with self.store.transaction():
                self.store.acquire_lock(transform_run_id)
            locked = True
            with self.store.transaction():
                lineage = self.store.load_lineage(transform_run_id)
                promotion_id, current_status = self.store.create_or_resume(lineage, fingerprint)
                if current_status == "succeeded":
                    self.store.verify_succeeded_promotion(promotion_id, lineage)
                    release_id = self.store.create_or_validate_release(lineage, promotion_id)
                    return self._result(promotion_id, lineage, release_id, True)

            for target in PROMOTION_TARGETS:
                counts = lineage.table_counts[target.source_table]
                audit = self.store.get_table_audit(promotion_id, target.source_table)
                if audit is None:
                    raise PromotionConsistencyError("Auditoria de destino desapareceu durante a promoção.")
                if audit[5] == "succeeded":
                    try:
                        with self.store.transaction():
                            self.store.verify_completed_table(promotion_id, target.source_table, counts)
                    except Exception:
                        self._mark_run_failed(promotion_id, "promotion_reconciliation_failed")
                        return self._result(promotion_id, lineage, None, False)
                    continue

                warning_codes = ALLOWED_WARNING_CODES.get(target.source_table, ())
                try:
                    with self.store.transaction():
                        self.store.begin_table(promotion_id, target.source_table, counts)
                        inserted = self.store.insert_table(
                            promotion_id, transform_run_id, target.source_table, warning_codes
                        )
                        if inserted != counts.eligible:
                            raise PromotionConsistencyError(
                                "Quantidade inserida não corresponde às linhas elegíveis STAGING."
                            )
                        self.store.finish_table(promotion_id, target.source_table, inserted)
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    raise PromotionInfrastructureError(
                        "Conexão perdida durante a promoção; reconcilie o checkpoint antes de retomar."
                    ) from None
                except Exception as exc:
                    code = _safe_error_code(exc)
                    try:
                        with self.store.transaction():
                            audit_after_error = self.store.get_table_audit(promotion_id, target.source_table)
                            if audit_after_error is not None and audit_after_error[5] == "succeeded":
                                self.store.verify_completed_table(promotion_id, target.source_table, counts)
                                continue
                            self.store.fail_table(
                                promotion_id, target.source_table, counts, warning_codes, code
                            )
                            self.store.mark_run_failed(promotion_id, code)
                    except (psycopg.OperationalError, psycopg.InterfaceError):
                        raise PromotionInfrastructureError(
                            "Falha ao reconciliar a promoção no banco; não repita sem consultar a auditoria."
                        ) from None
                    except Exception:
                        raise PromotionConsistencyError(
                            "Não foi possível registrar com segurança a falha do destino."
                        ) from None
                    return self._result(promotion_id, lineage, None, False)

            try:
                with self.store.transaction():
                    self.store.complete_run(promotion_id)
                with self.store.transaction():
                    release_id = self.store.create_or_validate_release(lineage, promotion_id)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                raise PromotionInfrastructureError(
                    "Falha ao validar a release; consulte promotion_run e dataset_release antes de retomar."
                ) from None
            except Exception:
                raise PromotionReleaseError(
                    "A promoção foi concluída, mas a release candidata não passou pela validação PostgreSQL."
                ) from None
            return self._result(promotion_id, lineage, release_id, False)
        finally:
            if locked:
                try:
                    with self.store.transaction():
                        self.store.release_lock(transform_run_id)
                except Exception:
                    pass

    def _mark_run_failed(self, promotion_run_id: int, error_code: str) -> None:
        with self.store.transaction():
            self.store.mark_run_failed(promotion_run_id, error_code)

    def _result(self, promotion_id: int, lineage: PromotionLineage,
                release_id: int | None, already_succeeded: bool) -> PromotionResult:
        state = self.store.run_state(promotion_id)
        status, completed, error_code = state
        return PromotionResult(
            str(status), already_succeeded, lineage.transform_run_id,
            lineage.raw_import_run_id, promotion_id, release_id, int(completed),
            self.store.table_results(promotion_id), error_code,
        )


def run_staging_to_curated(
    connection: psycopg.Connection,
    transform_run_id: int,
    *,
    root: Path | None = None,
) -> PromotionResult:
    """Promote using an injected idle connection to local ``olist_db`` only."""
    info = getattr(connection, "info", None)
    if info is None or info.dbname != "olist_db" or info.host not in {"127.0.0.1", "localhost", "::1"}:
        raise PromotionPreconditionError("Conexão recusada: destino deve ser olist_db em loopback.")
    if info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise PromotionPreconditionError("Finalize a transação atual antes de iniciar a promoção.")
    original_autocommit = connection.autocommit
    if not original_autocommit:
        connection.autocommit = True
    project_root = root or Path(__file__).resolve().parents[1]
    try:
        return StagingToCuratedOrchestrator(
            PostgresPromotionStore(connection), root=project_root
        ).run(transform_run_id)
    finally:
        if not original_autocommit:
            if connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                connection.rollback()
            connection.autocommit = False

