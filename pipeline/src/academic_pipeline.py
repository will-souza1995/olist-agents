"""Simple, unversioned RAW -> STAGING -> CURATED pipeline for academic use.

This module targets only the base schemas in SQL migrations 001-004. It does
not create connections, execute migrations, modify RAW, or create run/release
governance objects. The caller injects an already-open Psycopg connection.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Mapping, Sequence

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from src.ingestion.manifest import CSV_SPECS, TableSpec
from src.promotion_runner import (
    ALLOWED_WARNING_CODES,
    PromotionPreconditionError,
    is_status_eligible,
)
from src.transformation import (
    UnresolvedTransformationPolicy,
    transform_record,
)
from src.transformation import StagingRecord


CURATED_MAPPINGS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    # source table: (target table, target columns, source columns, conflict key)
    "olist_customers_dataset": (
        "customers",
        ("customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city",
         "customer_state", "source_file_id", "source_row_number"),
        ("customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city",
         "customer_state", "source_file_id", "source_row_number"),
        ("customer_id",),
    ),
    "olist_sellers_dataset": (
        "sellers",
        ("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state",
         "source_file_id", "source_row_number"),
        ("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state",
         "source_file_id", "source_row_number"),
        ("seller_id",),
    ),
    "olist_products_dataset": (
        "products",
        ("product_id", "product_category_name", "product_name_length",
         "product_description_length", "product_photos_qty", "product_weight_g",
         "product_length_cm", "product_height_cm", "product_width_cm",
         "source_file_id", "source_row_number"),
        ("product_id", "product_category_name", "product_name_lenght",
         "product_description_lenght", "product_photos_qty", "product_weight_g",
         "product_length_cm", "product_height_cm", "product_width_cm",
         "source_file_id", "source_row_number"),
        ("product_id",),
    ),
    "olist_orders_dataset": (
        "orders",
        ("order_id", "customer_id", "order_status", "order_purchase_timestamp",
         "order_approved_at", "order_delivered_carrier_date",
         "order_delivered_customer_date", "order_estimated_delivery_date",
         "source_file_id", "source_row_number"),
        ("order_id", "customer_id", "order_status", "order_purchase_timestamp",
         "order_approved_at", "order_delivered_carrier_date",
         "order_delivered_customer_date", "order_estimated_delivery_date",
         "source_file_id", "source_row_number"),
        ("order_id",),
    ),
    "olist_order_items_dataset": (
        "order_items",
        ("order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date",
         "price", "freight_value", "source_file_id", "source_row_number"),
        ("order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date",
         "price", "freight_value", "source_file_id", "source_row_number"),
        ("order_id", "order_item_id"),
    ),
    "olist_order_payments_dataset": (
        "order_payments",
        ("order_id", "payment_sequential", "payment_type", "payment_installments",
         "payment_value", "source_file_id", "source_row_number"),
        ("order_id", "payment_sequential", "payment_type", "payment_installments",
         "payment_value", "source_file_id", "source_row_number"),
        ("order_id", "payment_sequential"),
    ),
    "olist_order_reviews_dataset": (
        "order_reviews",
        ("review_id", "order_id", "review_score", "review_comment_title",
         "review_comment_message", "review_creation_date", "review_answer_timestamp",
         "source_file_id", "source_row_number"),
        ("review_id", "order_id", "review_score", "review_comment_title",
         "review_comment_message", "review_creation_date", "review_answer_timestamp",
         "source_file_id", "source_row_number"),
        ("review_id", "order_id"),
    ),
    "olist_geolocation_dataset": (
        "geolocation",
        ("source_file_id", "source_row_number", "geolocation_zip_code_prefix",
         "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"),
        ("source_file_id", "source_row_number", "geolocation_zip_code_prefix",
         "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"),
        ("source_file_id", "source_row_number"),
    ),
}

CURATED_ORDER = (
    "olist_customers_dataset",
    "olist_sellers_dataset",
    "product_category_name_translation",
    "olist_products_dataset",
    "olist_orders_dataset",
    "olist_order_items_dataset",
    "olist_order_payments_dataset",
    "olist_order_reviews_dataset",
    "olist_geolocation_dataset",
)


class AcademicPipelineError(RuntimeError):
    """Safe error raised when a row cannot be processed under approved rules."""


@dataclass(frozen=True)
class BlockedRecord:
    table_name: str
    source_file_id: int
    source_row_number: int
    reason_code: str


@dataclass
class AcademicPipelineReport:
    raw_to_staging: dict[str, int] = field(default_factory=dict)
    staging_statuses: dict[str, dict[str, int]] = field(default_factory=dict)
    curated: dict[str, int] = field(default_factory=dict)
    blocked_counts: Counter[str] = field(default_factory=Counter)
    blocked_samples: list[BlockedRecord] = field(default_factory=list)


class AcademicPipeline:
    """Transform and promote rows using only the base 001-004 schemas."""

    def __init__(
        self,
        connection: psycopg.Connection,
        *,
        batch_size: int = 2_000,
        blocked_sample_limit: int = 100,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size deve ser positivo.")
        if blocked_sample_limit < 0:
            raise ValueError("blocked_sample_limit não pode ser negativo.")
        self.connection = connection
        self.batch_size = batch_size
        self.blocked_sample_limit = blocked_sample_limit

    def run(self) -> AcademicPipelineReport:
        """Run the staging conversion, then the relational curated load."""
        self._require_idle_connection()
        report = AcademicPipelineReport()
        self.transform_raw_to_staging(report)
        self.promote_staging_to_curated(report)
        return report

    def transform_raw_to_staging(
        self, report: AcademicPipelineReport | None = None
    ) -> AcademicPipelineReport:
        self._require_idle_connection()
        report = report or AcademicPipelineReport()
        for spec in CSV_SPECS:
            report.raw_to_staging[spec.table_name] = 0
            report.staging_statuses[spec.table_name] = {
                "valid": 0, "warning": 0, "invalid": 0,
            }
            last_file_id = 0
            last_row_number = 0
            while True:
                with self.connection.transaction():
                    raw_rows = self._read_raw_batch(spec, last_file_id, last_row_number)
                    if not raw_rows:
                        break
                    records = []
                    for row in raw_rows:
                        source_file_id, source_row_number = int(row[0]), int(row[1])
                        values = dict(zip(spec.columns, row[2:], strict=True))
                        try:
                            records.append(transform_record(
                                spec.table_name, values, source_file_id, source_row_number
                            ))
                        except UnresolvedTransformationPolicy as exc:
                            raise AcademicPipelineError(
                                "Transformação interrompida por política pendente em "
                                f"{spec.table_name}, source_file_id={source_file_id}, "
                                f"source_row_number={source_row_number}, policy={exc.policy}."
                            ) from None
                    self._upsert_staging_batch(spec, records)
                last_file_id = int(raw_rows[-1][0])
                last_row_number = int(raw_rows[-1][1])
                report.raw_to_staging[spec.table_name] += len(records)
                for record in records:
                    report.staging_statuses[spec.table_name][record.validation_status] += 1
        return report

    def promote_staging_to_curated(
        self, report: AcademicPipelineReport | None = None
    ) -> AcademicPipelineReport:
        self._require_idle_connection()
        report = report or AcademicPipelineReport()
        customer_ids: set[str] = set()
        seller_ids: set[str] = set()
        product_ids: set[str] = set()
        order_ids: set[str] = set()
        category_names: set[str] = set()

        for source_table in CURATED_ORDER:
            if source_table == "product_category_name_translation":
                category_names = self._promote_categories(report)
                continue
            target_table, target_columns, source_columns, conflict_key = CURATED_MAPPINGS[
                source_table
            ]
            allowed_codes = ALLOWED_WARNING_CODES.get(source_table, ())
            count = 0
            last_file_id = 0
            last_row_number = 0
            while True:
                with self.connection.transaction():
                    rows = self._read_staging_batch(
                        source_table, CSV_SPEC_BY_TABLE[source_table],
                        last_file_id, last_row_number,
                    )
                    if not rows:
                        break
                    accepted: list[dict[str, object]] = []
                    for row in rows:
                        values = dict(zip(
                            self._staging_columns(CSV_SPEC_BY_TABLE[source_table]),
                            row,
                            strict=True,
                        ))
                        reason = self._eligibility_reason(values, allowed_codes)
                        if reason is None:
                            reason = self._reference_block_reason(
                                source_table, values, customer_ids, seller_ids,
                                product_ids, order_ids, category_names,
                            )
                        if reason:
                            self._record_blocked(report, source_table, values, reason)
                            continue
                        accepted.append({column: values[source]
                                         for column, source in zip(target_columns, source_columns,
                                                                   strict=True)})
                    count += self._upsert_curated_batch(
                        target_table, target_columns, conflict_key, accepted
                    )
                last_file_id = int(rows[-1][0])
                last_row_number = int(rows[-1][1])
                for entry in accepted:
                    if source_table == "olist_customers_dataset":
                        customer_ids.add(str(entry["customer_id"]))
                    elif source_table == "olist_sellers_dataset":
                        seller_ids.add(str(entry["seller_id"]))
                    elif source_table == "olist_products_dataset":
                        product_ids.add(str(entry["product_id"]))
                    elif source_table == "olist_orders_dataset":
                        order_ids.add(str(entry["order_id"]))
            report.curated[source_table] = count
        return report

    def _read_raw_batch(
        self, spec: TableSpec, last_file_id: int, last_row_number: int
    ) -> list[tuple[object, ...]]:
        columns = sql.SQL(",").join(sql.Identifier(column) for column in spec.columns)
        statement = sql.SQL(
            "SELECT source_file_id,source_row_number,{} FROM raw.{} "
            "WHERE (source_file_id,source_row_number)>(%s,%s) "
            "ORDER BY source_file_id,source_row_number LIMIT %s"
        ).format(columns, sql.Identifier(spec.table_name))
        return self.connection.execute(
            statement, (last_file_id, last_row_number, self.batch_size)
        ).fetchall()

    def _upsert_staging_batch(self, spec: TableSpec, records: Sequence[StagingRecord]) -> None:
        if not records:
            return
        columns = (
            "source_file_id", "source_row_number", "validation_status",
            "validation_errors", "validated_at", *spec.columns,
        )
        identifiers = sql.SQL(",").join(sql.Identifier(column) for column in columns)
        placeholders = sql.SQL(",").join(sql.Placeholder() for _ in columns)
        updates = sql.SQL(",").join(
            sql.SQL("{}=EXCLUDED.{}").format(sql.Identifier(column), sql.Identifier(column))
            for column in columns[2:]
        )
        statement = sql.SQL(
            "INSERT INTO staging.{} ({}) VALUES ({}) "
            "ON CONFLICT (source_file_id,source_row_number) DO UPDATE SET {}"
        ).format(sql.Identifier(spec.table_name), identifiers, placeholders, updates)
        parameters = []
        for record in records:
            row = record.as_staging_row()
            parameters.append((
                row["source_file_id"], row["source_row_number"], row["validation_status"],
                Jsonb(row["validation_errors"]), row["validated_at"],
                *(row[column] for column in spec.columns),
            ))
        with self.connection.cursor() as cursor:
            cursor.executemany(statement, parameters)

    @staticmethod
    def _staging_columns(spec: TableSpec) -> tuple[str, ...]:
        return (
            "source_file_id", "source_row_number", "validation_status",
            "validation_errors", *spec.columns,
        )

    def _read_staging_batch(
        self, table_name: str, spec: TableSpec, last_file_id: int, last_row_number: int
    ) -> list[tuple[object, ...]]:
        columns = sql.SQL(",").join(
            sql.Identifier(column) for column in self._staging_columns(spec)
        )
        statement = sql.SQL(
            "SELECT {} FROM staging.{} WHERE (source_file_id,source_row_number)>(%s,%s) "
            "ORDER BY source_file_id,source_row_number LIMIT %s"
        ).format(columns, sql.Identifier(table_name))
        return self.connection.execute(
            statement, (last_file_id, last_row_number, self.batch_size)
        ).fetchall()

    @staticmethod
    def _eligibility_reason(
        values: Mapping[str, object], allowed_codes: Sequence[str]
    ) -> str | None:
        status = str(values["validation_status"])
        errors = values["validation_errors"]
        try:
            eligible = is_status_eligible(status, errors, allowed_codes)  # type: ignore[arg-type]
        except PromotionPreconditionError:
            if status == "pending":
                return "pending_validation"
            raise AcademicPipelineError("Status de validação STAGING desconhecido.") from None
        if eligible:
            return None
        if status == "invalid":
            return "invalid_validation"
        if status == "warning":
            return "warning_not_authorized"
        return "not_eligible"

    @staticmethod
    def _reference_block_reason(
        source_table: str,
        values: Mapping[str, object],
        customer_ids: set[str],
        seller_ids: set[str],
        product_ids: set[str],
        order_ids: set[str],
        category_names: set[str],
    ) -> str | None:
        if source_table == "olist_products_dataset":
            category = values.get("product_category_name")
            return "missing_product_category" if category and str(category) not in category_names else None
        if source_table == "olist_orders_dataset":
            return "missing_customer" if str(values["customer_id"]) not in customer_ids else None
        if source_table == "olist_order_items_dataset":
            if str(values["order_id"]) not in order_ids:
                return "missing_order"
            if str(values["product_id"]) not in product_ids:
                return "missing_product"
            if str(values["seller_id"]) not in seller_ids:
                return "missing_seller"
        if source_table in {"olist_order_payments_dataset", "olist_order_reviews_dataset"}:
            return "missing_order" if str(values["order_id"]) not in order_ids else None
        return None

    def _promote_categories(self, report: AcademicPipelineReport) -> set[str]:
        product_spec = CSV_SPEC_BY_TABLE["olist_products_dataset"]
        translation_spec = CSV_SPEC_BY_TABLE["product_category_name_translation"]
        categories: set[str] = set()
        translations: dict[str, tuple[object, int, int]] = {}

        for row in self._read_all_staging("olist_products_dataset", product_spec):
            values = dict(zip(self._staging_columns(product_spec), row, strict=True))
            if self._eligibility_reason(values, ()) is None:
                category = values.get("product_category_name")
                if category:
                    categories.add(str(category))

        for row in self._read_all_staging(
            "product_category_name_translation", translation_spec
        ):
            values = dict(zip(self._staging_columns(translation_spec), row, strict=True))
            reason = self._eligibility_reason(values, ())
            category = values.get("product_category_name")
            if reason:
                self._record_blocked(report, "product_category_name_translation", values, reason)
            elif category:
                key = str(category)
                categories.add(key)
                translations.setdefault(key, (
                    values.get("product_category_name_english"),
                    int(values["source_file_id"]), int(values["source_row_number"]),
                ))

        statement = sql.SQL(
            "INSERT INTO curated.product_categories "
            "(product_category_name,product_category_name_english," 
            "translation_source_file_id,translation_source_row_number) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT (product_category_name) DO UPDATE SET "
            "product_category_name_english=EXCLUDED.product_category_name_english," 
            "translation_source_file_id=EXCLUDED.translation_source_file_id," 
            "translation_source_row_number=EXCLUDED.translation_source_row_number"
        )
        ordered = sorted(categories)
        count = 0
        for offset in range(0, len(ordered), self.batch_size):
            batch = ordered[offset:offset + self.batch_size]
            parameters = []
            for category in batch:
                translation = translations.get(category)
                parameters.append((category, *(translation or (None, None, None))))
            with self.connection.transaction():
                with self.connection.cursor() as cursor:
                    cursor.executemany(statement, parameters)
                    count += len(parameters)
        report.curated["product_category_name_translation"] = count
        return categories

    def _read_all_staging(self, table_name: str, spec: TableSpec):
        last_file_id = last_row_number = 0
        while True:
            with self.connection.transaction():
                rows = self._read_staging_batch(
                    table_name, spec, last_file_id, last_row_number
                )
            if not rows:
                return
            yield from rows
            last_file_id, last_row_number = int(rows[-1][0]), int(rows[-1][1])

    def _upsert_curated_batch(
        self,
        target_table: str,
        columns: Sequence[str],
        conflict_key: Sequence[str],
        rows: Sequence[Mapping[str, object]],
    ) -> int:
        if not rows:
            return 0
        identifiers = sql.SQL(",").join(sql.Identifier(column) for column in columns)
        placeholders = sql.SQL(",").join(sql.Placeholder() for _ in columns)
        conflict = sql.SQL(",").join(sql.Identifier(column) for column in conflict_key)
        update_columns = [column for column in columns if column not in conflict_key]
        updates = sql.SQL(",").join(
            sql.SQL("{}=EXCLUDED.{}").format(sql.Identifier(column), sql.Identifier(column))
            for column in update_columns
        )
        statement = sql.SQL(
            "INSERT INTO curated.{} ({}) VALUES ({}) ON CONFLICT ({}) DO UPDATE SET {}"
        ).format(sql.Identifier(target_table), identifiers, placeholders, conflict, updates)
        parameters = [tuple(row[column] for column in columns) for row in rows]
        with self.connection.cursor() as cursor:
            cursor.executemany(statement, parameters)
            return cursor.rowcount

    def _record_blocked(
        self,
        report: AcademicPipelineReport,
        table_name: str,
        values: Mapping[str, object],
        reason: str,
    ) -> None:
        report.blocked_counts[f"{table_name}:{reason}"] += 1
        if len(report.blocked_samples) < self.blocked_sample_limit:
            report.blocked_samples.append(BlockedRecord(
                table_name, int(values["source_file_id"]),
                int(values["source_row_number"]), reason,
            ))

    def _require_idle_connection(self) -> None:
        if self.connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise AcademicPipelineError(
                "A conexão deve estar sem transação ativa para confirmar cada lote."
            )


CSV_SPEC_BY_TABLE = {spec.table_name: spec for spec in CSV_SPECS}

