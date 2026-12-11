from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
import unittest

from src.ingestion.manifest import CSV_SPECS
from src.transformation import (
    RULES_BY_TABLE,
    UnresolvedTransformationPolicy,
    transform_record,
)


def _valid_raw_row(table_name: str, updates: dict[str, str] | None = None) -> dict[str, str]:
    rules = RULES_BY_TABLE[table_name]
    values = {}
    for column, rule in rules.items():
        if rule.kind == "integer" or rule.kind == "smallint":
            values[column] = "1"
        elif rule.kind == "numeric":
            values[column] = "1.25"
        elif rule.kind == "timestamp":
            values[column] = "2020-01-01 12:00:00"
        elif rule.max_length == 2:
            values[column] = "SP"
        elif rule.max_length == 5:
            values[column] = "01234"
        else:
            values[column] = "valor"
    if table_name == "olist_orders_dataset":
        values["order_status"] = "processing"
    values.update(updates or {})
    return values


def _transform(table_name: str, **updates: str):
    return transform_record(
        table_name,
        _valid_raw_row(table_name, updates),
        source_file_id=41,
        source_row_number=7,
        validated_at=datetime(2020, 1, 2, tzinfo=timezone.utc),
    )


class ManifestMappingTests(unittest.TestCase):
    def test_all_52_source_columns_have_exactly_one_staging_rule(self):
        self.assertEqual(sum(len(spec.columns) for spec in CSV_SPECS), 52)
        self.assertEqual(set(RULES_BY_TABLE), {spec.table_name for spec in CSV_SPECS})
        for spec in CSV_SPECS:
            with self.subTest(table=spec.table_name):
                self.assertEqual(tuple(RULES_BY_TABLE[spec.table_name]), spec.columns)
                result = transform_record(
                    spec.table_name,
                    _valid_raw_row(spec.table_name),
                    source_file_id=1,
                    source_row_number=1,
                )
                self.assertEqual(tuple(result.values), spec.columns)
                self.assertIn(result.validation_status, {"valid", "warning", "invalid"})

    def test_provenance_and_staging_payload_are_preserved(self):
        result = _transform("olist_customers_dataset")
        payload = result.as_staging_row()
        self.assertEqual((payload["source_file_id"], payload["source_row_number"]), (41, 7))
        self.assertEqual(payload["validation_status"], "valid")
        self.assertEqual(payload["validation_errors"], [])
        self.assertEqual(payload["validated_at"], datetime(2020, 1, 2, tzinfo=timezone.utc))


class DecimalConversionTests(unittest.TestCase):
    def test_money_uses_decimal_without_float(self):
        result = _transform("olist_order_items_dataset", price="123.40", freight_value="0.01")
        self.assertEqual(result.values["price"], Decimal("123.40"))
        self.assertEqual(result.values["freight_value"], Decimal("0.01"))
        self.assertNotIsInstance(result.values["price"], float)

    def test_coordinate_precision_23_20_is_exact(self):
        result = _transform(
            "olist_geolocation_dataset",
            geolocation_lat="-23.12345678901234567890",
            geolocation_lng="-46.98765432109876543210",
        )
        self.assertEqual(result.values["geolocation_lat"], Decimal("-23.12345678901234567890"))
        self.assertEqual(result.values["geolocation_lng"], Decimal("-46.98765432109876543210"))
        self.assertEqual(result.validation_status, "valid")

    def test_trailing_fractional_zeroes_do_not_cause_rounding_or_false_rejection(self):
        result = _transform("olist_order_items_dataset", price="12.3400")
        self.assertEqual(result.values["price"], Decimal("12.3400"))
        self.assertEqual(result.validation_status, "valid")

    def test_excess_scale_and_precision_return_null_and_sanitized_error(self):
        for value in ("12.345", "10000000000.00", "NaN", "1,25"):
            with self.subTest(value=value):
                result = _transform("olist_order_items_dataset", price=value)
                self.assertIsNone(result.values["price"])
                self.assertEqual(result.validation_status, "invalid")
                self.assertIn(
                    {"column": "price", "code": "invalid_numeric"},
                    [issue.as_dict() for issue in result.validation_errors],
                )
                self.assertNotIn(value, json.dumps([i.as_dict() for i in result.validation_errors]))

    def test_scientific_notation_is_blocked_pending_grammar_decision(self):
        with self.assertRaises(UnresolvedTransformationPolicy) as context:
            _transform("olist_order_items_dataset", price="1.23E+2")
        self.assertEqual(context.exception.policy, "scientific_notation_grammar")

    def test_literal_null_tokens_are_not_converted_to_sql_null(self):
        for token in ("NULL", r"\N"):
            result = _transform("olist_order_items_dataset", price=token)
            self.assertIsNone(result.values["price"])
            self.assertEqual(result.validation_errors[0].code, "invalid_numeric")
            text_result = _transform("olist_customers_dataset", customer_id=token)
            self.assertEqual(text_result.values["customer_id"], token)


class TimestampAndOptionalityTests(unittest.TestCase):
    def test_timestamp_preserves_full_time_and_fraction(self):
        result = _transform(
            "olist_order_items_dataset",
            shipping_limit_date="2017-12-31 23:59:58.123456",
        )
        self.assertEqual(
            result.values["shipping_limit_date"],
            datetime(2017, 12, 31, 23, 59, 58, 123456),
        )
        self.assertIsNone(result.values["shipping_limit_date"].tzinfo)

    def test_invalid_timestamp_becomes_none_and_marks_row_invalid(self):
        result = _transform("olist_order_items_dataset", shipping_limit_date="2017-02-30 09:00:00")
        self.assertIsNone(result.values["shipping_limit_date"])
        self.assertIn("invalid_timestamp", [issue.code for issue in result.validation_errors])

    def test_timezone_or_date_only_timestamp_is_rejected(self):
        for value in ("2017-01-02", "2017-01-02 03:04:05+03:00"):
            with self.subTest(value=value):
                result = _transform("olist_order_items_dataset", shipping_limit_date=value)
                self.assertIsNone(result.values["shipping_limit_date"])
                self.assertEqual(result.validation_errors[0].code, "invalid_timestamp")

    def test_empty_required_timestamp_is_null_with_error(self):
        result = _transform("olist_order_items_dataset", shipping_limit_date="")
        self.assertIsNone(result.values["shipping_limit_date"])
        self.assertEqual(result.validation_errors[0].code, "empty_required_value")

    def test_approved_optional_empty_text_and_products_become_none(self):
        review = _transform("olist_order_reviews_dataset", review_comment_message="")
        self.assertIsNone(review.values["review_comment_message"])
        self.assertEqual(review.validation_status, "valid")
        product = _transform("olist_products_dataset", product_category_name="", product_weight_g="")
        self.assertIsNone(product.values["product_category_name"])
        self.assertIsNone(product.values["product_weight_g"])
        self.assertEqual(product.validation_status, "valid")

    def test_required_empty_text_is_preserved_and_invalid(self):
        result = _transform("olist_customers_dataset", customer_city="")
        self.assertEqual(result.values["customer_city"], "")
        self.assertEqual(result.validation_status, "invalid")
        self.assertEqual(result.validation_errors[0].code, "empty_required_value")

    def test_order_missingness_expected_by_status_and_delivered_warning(self):
        canceled = _transform(
            "olist_orders_dataset",
            order_status="canceled",
            order_approved_at="",
            order_delivered_carrier_date="",
            order_delivered_customer_date="",
        )
        self.assertEqual(canceled.validation_status, "valid")
        self.assertIsNone(canceled.values["order_approved_at"])
        delivered = _transform(
            "olist_orders_dataset",
            order_status="delivered",
            order_approved_at="",
        )
        self.assertEqual(delivered.validation_status, "warning")
        self.assertIsNone(delivered.values["order_approved_at"])
        self.assertEqual(
            [issue.as_dict() for issue in delivered.validation_errors],
            [{"column": "order_approved_at", "code": "unexpected_missing_delivered_timestamp", "severity": "warning"}],
        )

    def test_delivered_missing_fields_are_individual_warnings_in_stable_order(self):
        columns = (
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
        )
        for missing_column in columns:
            with self.subTest(column=missing_column):
                result = _transform("olist_orders_dataset", order_status="delivered", **{missing_column: ""})
                self.assertEqual(result.validation_status, "warning")
                self.assertIsNone(result.values[missing_column])
                self.assertEqual(
                    [(issue.column, issue.code, issue.severity) for issue in result.validation_errors],
                    [(missing_column, "unexpected_missing_delivered_timestamp", "warning")],
                )

        both = _transform(
            "olist_orders_dataset", order_status="delivered",
            order_delivered_carrier_date="", order_delivered_customer_date="",
        )
        self.assertEqual(both.validation_status, "warning")
        self.assertIsNone(both.values["order_delivered_carrier_date"])
        self.assertIsNone(both.values["order_delivered_customer_date"])
        self.assertEqual(
            [(issue.column, issue.code) for issue in both.validation_errors],
            [
                ("order_delivered_carrier_date", "unexpected_missing_delivered_timestamp"),
                ("order_delivered_customer_date", "unexpected_missing_delivered_timestamp"),
            ],
        )

    def test_estimated_delivery_keeps_timestamp_type_and_hour(self):
        result = _transform(
            "olist_orders_dataset",
            order_estimated_delivery_date="2018-03-14 17:42:09",
        )
        self.assertEqual(result.values["order_estimated_delivery_date"], datetime(2018, 3, 14, 17, 42, 9))


class DomainAndWarningTests(unittest.TestCase):
    def test_cep_and_uf_overlength_are_flagged_without_truncation(self):
        values = _valid_raw_row("olist_customers_dataset", {
            "customer_zip_code_prefix": "012345",
            "customer_state": "ABC",
        })
        result = transform_record("olist_customers_dataset", values, 5, 9)
        self.assertEqual(result.values["customer_zip_code_prefix"], "012345")
        self.assertEqual(result.values["customer_state"], "ABC")
        self.assertEqual(
            [(issue.column, issue.code) for issue in result.validation_errors],
            [
                ("customer_zip_code_prefix", "max_length_exceeded"),
                ("customer_state", "max_length_exceeded"),
            ],
        )

    def test_outside_global_coordinate_limits_is_retained_without_rejection(self):
        result = _transform(
            "olist_geolocation_dataset", geolocation_lat="91", geolocation_lng="181"
        )
        self.assertEqual(result.values["geolocation_lat"], Decimal("91"))
        self.assertEqual(result.values["geolocation_lng"], Decimal("181"))
        self.assertEqual(result.validation_status, "warning")
        self.assertEqual(
            [(issue.column, issue.code, issue.severity) for issue in result.validation_errors],
            [
                ("geolocation_lat", "outside_expected_geography", "warning"),
                ("geolocation_lng", "outside_expected_geography", "warning"),
            ],
        )

    def test_unexpected_missing_value_is_warning_and_keeps_typed_null(self):
        result = _transform(
            "olist_orders_dataset",
            order_status="shipped",
            order_approved_at="",
            order_delivered_carrier_date="",
        )
        self.assertEqual(result.validation_status, "warning")
        self.assertIsNone(result.values["order_approved_at"])
        self.assertIsNone(result.values["order_delivered_carrier_date"])
        self.assertEqual(
            [(issue.column, issue.code, issue.severity) for issue in result.validation_errors],
            [
                ("order_approved_at", "unexpected_missing_value", "warning"),
                ("order_delivered_carrier_date", "unexpected_missing_value", "warning"),
            ],
        )

    def test_outside_brazil_box_warns_but_retains_global_coordinates(self):
        result = _transform(
            "olist_geolocation_dataset",
            geolocation_lat="20.0",
            geolocation_lng="-100.0",
        )
        self.assertEqual(result.validation_status, "warning")
        self.assertEqual(result.values["geolocation_lat"], Decimal("20.0"))
        self.assertEqual(result.values["geolocation_lng"], Decimal("-100.0"))
        self.assertEqual(
            {issue.code for issue in result.validation_errors},
            {"outside_expected_geography"},
        )

    def test_invalid_has_priority_over_warning(self):
        result = _transform(
            "olist_geolocation_dataset",
            geolocation_lat="20",
            geolocation_lng="-100",
            geolocation_zip_code_prefix="123456",
        )
        self.assertEqual(result.validation_status, "invalid")
        self.assertIn("outside_expected_geography", [i.code for i in result.validation_errors])
        self.assertIn("max_length_exceeded", [i.code for i in result.validation_errors])

    def test_inverted_approved_temporal_sequences_are_warnings_and_preserved(self):
        result = _transform(
            "olist_orders_dataset",
            order_status="delivered",
            order_purchase_timestamp="2018-01-01 10:00:00",
            order_approved_at="2018-01-01 12:00:00",
            order_delivered_carrier_date="2018-01-01 11:00:00",
            order_delivered_customer_date="2018-01-01 10:30:00",
        )
        self.assertEqual(result.validation_status, "warning")
        self.assertEqual(result.values["order_delivered_carrier_date"], datetime(2018, 1, 1, 11))
        self.assertEqual(result.values["order_delivered_customer_date"], datetime(2018, 1, 1, 10, 30))
        self.assertEqual(
            [i.as_dict() for i in result.validation_errors],
            [
                {
                    "column": "order_delivered_carrier_date",
                    "code": "invalid_temporal_sequence",
                    "severity": "warning",
                    "related_column": "order_approved_at",
                },
                {
                    "column": "order_delivered_customer_date",
                    "code": "invalid_temporal_sequence",
                    "severity": "warning",
                    "related_column": "order_delivered_carrier_date",
                },
            ],
        )

    def test_late_delivery_is_not_a_validation_warning(self):
        result = _transform(
            "olist_orders_dataset",
            order_status="delivered",
            order_purchase_timestamp="2018-01-01 10:00:00",
            order_approved_at="2018-01-01 10:10:00",
            order_delivered_carrier_date="2018-01-02 10:00:00",
            order_delivered_customer_date="2018-02-01 10:00:00",
            order_estimated_delivery_date="2018-01-10 00:00:00",
        )
        self.assertEqual(result.validation_status, "valid")
        self.assertEqual(result.validation_errors, ())


class TextSafetyAndPendingRulesTests(unittest.TestCase):
    def test_text_preserves_spaces_accent_newline_and_literal_null_tokens(self):
        text = "  São José, linha 1\nlinha 2  "
        for value in (text, "NULL", r"\N"):
            result = _transform("olist_customers_dataset", customer_city=value)
            self.assertEqual(result.values["customer_city"], value)

    def test_validation_errors_never_echo_rejected_values_or_review_content(self):
        rejected = "synthetic-secret-like-invalid-number"
        comment = "synthetic customer review must stay out of errors"
        result = _transform(
            "olist_order_reviews_dataset",
            review_score=rejected,
            review_comment_message=comment,
        )
        serialized_errors = json.dumps([issue.as_dict() for issue in result.validation_errors])
        self.assertNotIn(rejected, serialized_errors)
        self.assertNotIn(comment, serialized_errors)
        self.assertEqual(result.values["review_comment_message"], comment)

    def test_untranslated_category_remains_exact_text_without_error(self):
        category = "categoria_origem_sem_traducao"
        result = _transform("olist_products_dataset", product_category_name=category)
        self.assertEqual(result.values["product_category_name"], category)
        self.assertEqual(result.validation_status, "valid")

    def test_unapproved_enum_and_uf_membership_rules_are_not_invented(self):
        order = _transform("olist_orders_dataset", order_status="future_status")
        self.assertEqual(order.values["order_status"], "future_status")
        self.assertEqual(order.validation_status, "valid")
        customer = _transform("olist_customers_dataset", customer_state="ZZ")
        self.assertEqual(customer.values["customer_state"], "ZZ")
        self.assertEqual(customer.validation_status, "valid")

    def test_input_shape_and_none_values_are_rejected_without_echoing(self):
        row = _valid_raw_row("olist_customers_dataset")
        row["customer_city"] = None  # type: ignore[assignment]
        with self.assertRaisesRegex(ValueError, "strings não nulas"):
            transform_record("olist_customers_dataset", row, 1, 1)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "manifesto"):
            transform_record("olist_customers_dataset", {"unexpected": "value"}, 1, 1)


if __name__ == "__main__":
    unittest.main()
