from __future__ import annotations

import unittest
from collections import Counter

from src.academic_preflight import (
    TablePreflight,
    _Candidates,
    _count_unique,
    _reconcile_curated,
)
from src.ingestion.manifest import CSV_SPECS


class AcademicPreflightTests(unittest.TestCase):
    def test_reconciliation_counts_rows_after_reference_checks_and_deduplicates_keys(self):
        candidates = _Candidates(
            customers={"customer-1"},
            sellers={"seller-1"},
            products={"product-1"},
            product_categories={"translated", "untranslated"},
            translations={"translated"},
            orders=[("order-1", "customer-1"), ("orphan-order", "missing-customer")],
            items=[
                ("order-1", 1, "product-1", "seller-1"),
                ("order-1", 2, "missing-product", "seller-1"),
            ],
            payments=[("order-1", 1), ("orphan-order", 1)],
            reviews=[("review-1", "order-1"), ("review-2", "orphan-order")],
        )
        stats = {spec.table_name: TablePreflight(eligible_count=1)
                 for spec in CSV_SPECS}
        stats["olist_geolocation_dataset"].eligible_count = 3
        blocked = Counter()

        no_translation = _reconcile_curated(candidates, stats, blocked)

        self.assertEqual(no_translation, 1)
        self.assertEqual(blocked["olist_orders_dataset:missing_customer"], 1)
        self.assertEqual(blocked["olist_order_items_dataset:missing_product"], 1)
        self.assertEqual(blocked["olist_order_payments_dataset:missing_order"], 1)
        self.assertEqual(blocked["olist_order_reviews_dataset:missing_order"], 1)
        self.assertEqual(stats["olist_orders_dataset"].estimated_curated_distinct_rows, 1)
        self.assertEqual(stats["olist_order_items_dataset"].estimated_curated_distinct_rows, 1)
        self.assertEqual(stats["product_category_name_translation"].estimated_curated_distinct_rows, 2)
        self.assertEqual(stats["olist_geolocation_dataset"].estimated_curated_distinct_rows, 3)

    def test_unique_business_key_estimate_collapses_upsert_conflicts(self):
        self.assertEqual(_count_unique([("order-1", 1), ("order-1", 1), ("order-1", 2)]),
                         (2, 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
