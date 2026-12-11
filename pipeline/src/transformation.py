"""Pure, row-level conversion from the Olist RAW text contract to STAGING types.

This module deliberately performs no I/O. Database batching, reference lookups,
checkpoints, and promotion belong to later implementation stages.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Mapping

from src.ingestion.manifest import CSV_SPECS


class TransformInputError(ValueError):
    """The row shape or provenance is structurally unusable."""


class UnresolvedTransformationPolicy(RuntimeError):
    """A row needs a business rule that the reviewed documents leave pending."""

    def __init__(self, table_name: str, column: str, policy: str) -> None:
        self.table_name = table_name
        self.column = column
        self.policy = policy
        super().__init__(
            f"Política pendente '{policy}' para {table_name}.{column}; "
            "a linha não foi classificada nem convertida."
        )


@dataclass(frozen=True)
class ColumnRule:
    kind: str
    optional_empty: bool = False
    precision: int | None = None
    scale: int | None = None
    max_length: int | None = None


@dataclass(frozen=True)
class ValidationIssue:
    column: str
    code: str
    severity: str = "error"
    related_column: str | None = None

    def as_dict(self) -> dict[str, str]:
        result = {"column": self.column, "code": self.code}
        if self.severity != "error":
            result["severity"] = self.severity
        if self.related_column is not None:
            result["related_column"] = self.related_column
        return result


@dataclass(frozen=True)
class StagingRecord:
    table_name: str
    source_file_id: int
    source_row_number: int
    values: dict[str, object]
    validation_status: str
    validation_errors: tuple[ValidationIssue, ...]
    validated_at: datetime

    def as_staging_row(self) -> dict[str, object]:
        """Return a mapping matching the STAGING columns for a future writer."""
        return {
            "source_file_id": self.source_file_id,
            "source_row_number": self.source_row_number,
            "validation_status": self.validation_status,
            "validation_errors": [issue.as_dict() for issue in self.validation_errors],
            "validated_at": self.validated_at,
            **self.values,
        }


_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_DECIMAL_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$")
_SCIENTIFIC_RE = re.compile(
    r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)[eE][+-]?[0-9]+$"
)
_TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?$"
)


def _table_rules(
    table_name: str,
    optional: tuple[str, ...] = (),
    overrides: Mapping[str, ColumnRule] | None = None,
) -> dict[str, ColumnRule]:
    spec = next((item for item in CSV_SPECS if item.table_name == table_name), None)
    if spec is None:
        raise RuntimeError(f"Tabela ausente no manifesto: {table_name}")
    rules = {
        column: ColumnRule("text", optional_empty=column in optional)
        for column in spec.columns
    }
    for column, override in (overrides or {}).items():
        rules[column] = replace(override, optional_empty=column in optional)
    if tuple(rules) != spec.columns:
        raise RuntimeError(f"Regras não correspondem à ordem do manifesto: {table_name}")
    return rules


_TEXT = ColumnRule("text")
_INTEGER = ColumnRule("integer")
_SMALLINT = ColumnRule("smallint")
_TIMESTAMP = ColumnRule("timestamp")
_NUMERIC_COORDINATE = ColumnRule("numeric", precision=23, scale=20)
_NUMERIC_MONEY = ColumnRule("numeric", precision=12, scale=2)
_CEP = ColumnRule("text", max_length=5)
_UF = ColumnRule("text", max_length=2)

RULES_BY_TABLE: dict[str, dict[str, ColumnRule]] = {
    "olist_customers_dataset": _table_rules(
        "olist_customers_dataset",
        overrides={"customer_zip_code_prefix": _CEP, "customer_state": _UF},
    ),
    "olist_geolocation_dataset": _table_rules(
        "olist_geolocation_dataset",
        overrides={
            "geolocation_zip_code_prefix": _CEP,
            "geolocation_lat": _NUMERIC_COORDINATE,
            "geolocation_lng": _NUMERIC_COORDINATE,
            "geolocation_state": _UF,
        },
    ),
    "olist_order_items_dataset": _table_rules(
        "olist_order_items_dataset",
        overrides={
            "order_item_id": _INTEGER,
            "shipping_limit_date": _TIMESTAMP,
            "price": _NUMERIC_MONEY,
            "freight_value": _NUMERIC_MONEY,
        },
    ),
    "olist_order_payments_dataset": _table_rules(
        "olist_order_payments_dataset",
        overrides={
            "payment_sequential": _INTEGER,
            "payment_installments": _INTEGER,
            "payment_value": _NUMERIC_MONEY,
        },
    ),
    "olist_order_reviews_dataset": _table_rules(
        "olist_order_reviews_dataset",
        optional=("review_comment_title", "review_comment_message"),
        overrides={
            "review_score": _SMALLINT,
            "review_creation_date": _TIMESTAMP,
            "review_answer_timestamp": _TIMESTAMP,
        },
    ),
    "olist_orders_dataset": _table_rules(
        "olist_orders_dataset",
        optional=(
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
        ),
        overrides={
            "order_purchase_timestamp": _TIMESTAMP,
            "order_approved_at": _TIMESTAMP,
            "order_delivered_carrier_date": _TIMESTAMP,
            "order_delivered_customer_date": _TIMESTAMP,
            "order_estimated_delivery_date": _TIMESTAMP,
        },
    ),
    "olist_products_dataset": _table_rules(
        "olist_products_dataset",
        optional=(
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ),
        overrides={
            column: _INTEGER
            for column in (
                "product_name_lenght",
                "product_description_lenght",
                "product_photos_qty",
                "product_weight_g",
                "product_length_cm",
                "product_height_cm",
                "product_width_cm",
            )
        },
    ),
    "olist_sellers_dataset": _table_rules(
        "olist_sellers_dataset",
        overrides={"seller_zip_code_prefix": _CEP, "seller_state": _UF},
    ),
    "product_category_name_translation": _table_rules(
        "product_category_name_translation"
    ),
}

_EXPECTED_MISSING = {
    "order_approved_at": {"created", "canceled"},
    "order_delivered_carrier_date": {
        "approved", "canceled", "created", "invoiced", "processing", "unavailable"
    },
    "order_delivered_customer_date": {
        "approved", "canceled", "created", "invoiced", "processing", "shipped", "unavailable"
    },
}
_DELIVERED_MISSING_TIMESTAMP_COLUMNS = (
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
)
_BRAZIL_REFERENCE_BOX = {
    "geolocation_lat": (Decimal("-34"), Decimal("6")),
    "geolocation_lng": (Decimal("-74"), Decimal("-34")),
}


def _fits_numeric(value: Decimal, precision: int, scale: int) -> bool:
    """Check a fixed NUMERIC typmod without quantizing or rounding."""
    if not value.is_finite():
        return False
    sign, digits_tuple, exponent = value.as_tuple()
    digits = list(digits_tuple)
    if not any(digits):
        return True
    while digits and digits[-1] == 0:
        digits.pop()
        exponent += 1
    fractional_digits = max(0, -exponent)
    integer_digits = max(0, len(digits) + exponent)
    return fractional_digits <= scale and integer_digits <= precision - scale


def _parse_numeric(raw: str, rule: ColumnRule) -> Decimal:
    if _SCIENTIFIC_RE.fullmatch(raw):
        raise UnresolvedTransformationPolicy(
            "numeric", "numeric_value", "scientific_notation_grammar"
        )
    if not _DECIMAL_RE.fullmatch(raw):
        raise InvalidOperation
    value = Decimal(raw)
    if not value.is_finite():
        raise InvalidOperation
    assert rule.precision is not None and rule.scale is not None
    if not _fits_numeric(value, rule.precision, rule.scale):
        raise InvalidOperation
    return value


def _parse_integer(raw: str, kind: str) -> int:
    if not _INT_RE.fullmatch(raw):
        raise ValueError
    value = int(raw)
    lower, upper = {
        "integer": (-(2**31), 2**31 - 1),
        "smallint": (-(2**15), 2**15 - 1),
    }[kind]
    if not lower <= value <= upper:
        raise ValueError
    return value


def _parse_timestamp(raw: str) -> datetime:
    if not _TIMESTAMP_RE.fullmatch(raw):
        raise ValueError
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is not None:
        raise ValueError
    return parsed


def _status_for(issues: list[ValidationIssue]) -> str:
    if any(issue.severity == "error" for issue in issues):
        return "invalid"
    if any(issue.severity == "warning" for issue in issues):
        return "warning"
    return "valid"


def transform_record(
    table_name: str,
    raw_values: Mapping[str, str],
    source_file_id: int,
    source_row_number: int,
    *,
    validated_at: datetime | None = None,
) -> StagingRecord:
    """Convert one RAW business row, retaining source identity and safe errors.

    The function does not check cross-table references or unresolved domain
    enums, and never includes rejected source values in validation errors.
    """
    if table_name not in RULES_BY_TABLE:
        raise TransformInputError("Tabela não está no mapeamento aprovado.")
    if not isinstance(source_file_id, int) or source_file_id <= 0:
        raise TransformInputError("source_file_id deve ser um inteiro positivo.")
    if not isinstance(source_row_number, int) or source_row_number <= 0:
        raise TransformInputError("source_row_number deve ser um inteiro positivo.")

    rules = RULES_BY_TABLE[table_name]
    if set(raw_values) != set(rules):
        raise TransformInputError("Colunas da linha diferem do manifesto aprovado.")
    if any(not isinstance(value, str) for value in raw_values.values()):
        raise TransformInputError("Valores RAW devem chegar como strings não nulas.")

    issues: list[ValidationIssue] = []
    values: dict[str, object] = {}
    for column, rule in rules.items():
        raw = raw_values[column]
        if rule.kind == "text":
            if raw == "" and rule.optional_empty:
                values[column] = None
                continue
            values[column] = raw
            if raw == "":
                issues.append(ValidationIssue(column, "empty_required_value"))
            elif rule.max_length is not None and len(raw) > rule.max_length:
                issues.append(ValidationIssue(column, "max_length_exceeded"))
            continue

        if raw == "" and rule.optional_empty:
            values[column] = None
            continue
        if raw == "":
            values[column] = None
            issues.append(ValidationIssue(column, "empty_required_value"))
            continue

        try:
            if rule.kind in {"integer", "smallint"}:
                values[column] = _parse_integer(raw, rule.kind)
            elif rule.kind == "numeric":
                try:
                    values[column] = _parse_numeric(raw, rule)
                except UnresolvedTransformationPolicy as exc:
                    raise UnresolvedTransformationPolicy(table_name, column, exc.policy) from None
            elif rule.kind == "timestamp":
                values[column] = _parse_timestamp(raw)
            else:
                raise RuntimeError(f"Tipo de coluna não implementado: {rule.kind}")
        except (InvalidOperation, ValueError):
            values[column] = None
            code = "invalid_numeric" if rule.kind == "numeric" else (
                "invalid_integer" if rule.kind in {"integer", "smallint"} else "invalid_timestamp"
            )
            issues.append(ValidationIssue(column, code))

    if table_name == "olist_orders_dataset":
        status = raw_values["order_status"]
        for column in _DELIVERED_MISSING_TIMESTAMP_COLUMNS:
            if raw_values[column] != "":
                continue
            if status == "delivered":
                issues.append(ValidationIssue(
                    column, "unexpected_missing_delivered_timestamp", "warning"
                ))
                continue
            if status not in _EXPECTED_MISSING[column]:
                if status not in {
                    "approved", "canceled", "created", "invoiced",
                    "processing", "shipped", "unavailable",
                }:
                    raise UnresolvedTransformationPolicy(
                        table_name, column, "unknown_order_status_missing_timestamp"
                    )
                issues.append(ValidationIssue(column, "unexpected_missing_value", "warning"))

        approval = values["order_approved_at"]
        carrier = values["order_delivered_carrier_date"]
        delivered = values["order_delivered_customer_date"]
        if isinstance(approval, datetime) and isinstance(carrier, datetime) and carrier < approval:
            issues.append(ValidationIssue(
                "order_delivered_carrier_date", "invalid_temporal_sequence", "warning",
                related_column="order_approved_at",
            ))
        if isinstance(carrier, datetime) and isinstance(delivered, datetime) and delivered < carrier:
            issues.append(ValidationIssue(
                "order_delivered_customer_date", "invalid_temporal_sequence", "warning",
                related_column="order_delivered_carrier_date",
            ))

    if table_name == "olist_geolocation_dataset":
        for column, (lower, upper) in _BRAZIL_REFERENCE_BOX.items():
            coordinate = values[column]
            if isinstance(coordinate, Decimal) and not lower <= coordinate <= upper:
                issues.append(ValidationIssue(column, "outside_expected_geography", "warning"))

    evaluated_at = validated_at or datetime.now(timezone.utc)
    if evaluated_at.tzinfo is None:
        raise TransformInputError("validated_at precisa incluir fuso horário.")
    return StagingRecord(
        table_name=table_name,
        source_file_id=source_file_id,
        source_row_number=source_row_number,
        values=values,
        validation_status=_status_for(issues),
        validation_errors=tuple(issues),
        validated_at=evaluated_at.astimezone(timezone.utc),
    )
