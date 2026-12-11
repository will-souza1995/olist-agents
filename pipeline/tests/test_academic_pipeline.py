from __future__ import annotations

import unittest

from src.academic_pipeline import (
    CURATED_MAPPINGS,
    CURATED_ORDER,
    AcademicPipeline,
)
from src.promotion_runner import ALLOWED_WARNING_CODES


class AcademicPipelineUnitTests(unittest.TestCase):
    def test_curated_order_respects_base_schema_dependencies(self):
        self.assertLess(CURATED_ORDER.index("olist_customers_dataset"),
                        CURATED_ORDER.index("olist_orders_dataset"))
        self.assertLess(CURATED_ORDER.index("product_category_name_translation"),
                        CURATED_ORDER.index("olist_products_dataset"))
        self.assertLess(CURATED_ORDER.index("olist_products_dataset"),
                        CURATED_ORDER.index("olist_order_items_dataset"))
        self.assertLess(CURATED_ORDER.index("olist_sellers_dataset"),
                        CURATED_ORDER.index("olist_order_items_dataset"))
        self.assertEqual(len(CURATED_ORDER), 9)

    def test_existing_warning_policy_is_used(self):
        self.assertEqual(
            ALLOWED_WARNING_CODES["olist_orders_dataset"],
            ("invalid_temporal_sequence", "unexpected_missing_delivered_timestamp"),
        )
        self.assertEqual(
            ALLOWED_WARNING_CODES["olist_geolocation_dataset"],
            ("outside_expected_geography",),
        )
        self.assertNotIn("olist_order_items_dataset", ALLOWED_WARNING_CODES)

    def test_invalid_pending_and_unapproved_warning_are_blocked(self):
        self.assertEqual(AcademicPipeline._eligibility_reason(
            {"validation_status": "invalid", "validation_errors": []}, ()
        ), "invalid_validation")
        self.assertEqual(AcademicPipeline._eligibility_reason(
            {"validation_status": "pending", "validation_errors": []}, ()
        ), "pending_validation")
        self.assertEqual(AcademicPipeline._eligibility_reason(
            {"validation_status": "warning",
             "validation_errors": [{"severity": "warning", "code": "unknown_warning"}]}, ()
        ), "warning_not_authorized")

    def test_only_explicitly_allowed_warning_is_eligible(self):
        row = {
            "validation_status": "warning",
            "validation_errors": [{
                "severity": "warning", "code": "outside_expected_geography",
            }],
        }
        self.assertIsNone(AcademicPipeline._eligibility_reason(
            row, ALLOWED_WARNING_CODES["olist_geolocation_dataset"]
        ))

    def test_curated_column_mappings_match_base_ddl_names(self):
        target, target_cols, source_cols, conflict = CURATED_MAPPINGS[
            "olist_products_dataset"
        ]
        self.assertEqual(target, "products")
        self.assertEqual(target_cols[2:4], (
            "product_name_length", "product_description_length",
        ))
        self.assertEqual(source_cols[2:4], (
            "product_name_lenght", "product_description_lenght",
        ))
        self.assertEqual(conflict, ("product_id",))

    def test_missing_relationship_is_reported_without_rejecting_other_records(self):
        reason = AcademicPipeline._reference_block_reason(
            "olist_orders_dataset",
            {"customer_id": "unmatched-synthetic-customer"},
            set(), set(), set(), set(), set(),
        )
        self.assertEqual(reason, "missing_customer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
