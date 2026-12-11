import unittest
from pathlib import Path
import tempfile

from src.promotion_runner import (
    ALLOWED_WARNING_CODES,
    PROMOTION_FINGERPRINT_PATHS,
    PROMOTION_TARGETS,
    PromotionPreconditionError,
    compute_model_fingerprint,
    is_status_eligible,
    is_warning_eligible,
)


class PromotionPolicyTests(unittest.TestCase):
    def test_valid_rows_require_no_validation_errors(self):
        self.assertTrue(is_status_eligible("valid", [], ()))
        self.assertFalse(is_status_eligible("valid", [{"code": "any"}], ()))

    def test_invalid_rows_are_never_eligible(self):
        self.assertFalse(is_status_eligible("invalid", [], ()))

    def test_pending_rows_block_promotion(self):
        with self.assertRaises(PromotionPreconditionError):
            is_status_eligible("pending", [], ())

    def test_only_explicit_warning_codes_are_eligible(self):
        allowed = ALLOWED_WARNING_CODES["olist_geolocation_dataset"]
        self.assertTrue(is_warning_eligible(
            [{"severity": "warning", "code": "outside_expected_geography"}], allowed))
        self.assertFalse(is_warning_eligible(
            [{"severity": "warning", "code": "unknown_warning"}], allowed))
        self.assertFalse(is_warning_eligible(
            [{"severity": "error", "code": "outside_expected_geography"}], allowed))
        self.assertFalse(is_warning_eligible([], allowed))

    def test_dependencies_are_ordered_before_dependent_tables(self):
        order = [target.curated_table for target in PROMOTION_TARGETS]
        self.assertLess(order.index("customers"), order.index("orders"))
        self.assertLess(order.index("product_categories"), order.index("products"))
        self.assertLess(order.index("products"), order.index("order_items"))
        self.assertLess(order.index("sellers"), order.index("order_items"))
        self.assertLess(order.index("orders"), order.index("order_payments"))
        self.assertLess(order.index("orders"), order.index("order_reviews"))
        self.assertEqual(len(order), 9)


class PromotionFingerprintTests(unittest.TestCase):
    REQUIRED_INPUT_PATHS = (
        Path("src/ingestion/manifest.py"),
        Path("database/sql/006_staging_transform_audit.sql"),
        Path("database/sql/008_staging_run_versioning.sql"),
    )

    def test_fingerprint_tracks_each_new_contract_and_versioning_input(self):
        for relative in self.REQUIRED_INPUT_PATHS:
            with self.subTest(path=relative.as_posix()):
                self.assertIn(relative, PROMOTION_FINGERPRINT_PATHS)

    def test_fingerprint_changes_when_each_required_input_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in PROMOTION_FINGERPRINT_PATHS:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(f"synthetic:{relative.as_posix()}\n".encode())

            baseline = compute_model_fingerprint(root)
            for relative in self.REQUIRED_INPUT_PATHS:
                with self.subTest(path=relative.as_posix()):
                    path = root / relative
                    original = path.read_bytes()
                    path.write_bytes(original + b"changed\n")
                    self.assertNotEqual(baseline, compute_model_fingerprint(root))
                    path.write_bytes(original)

    def test_fingerprint_is_deterministic_for_identical_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in PROMOTION_FINGERPRINT_PATHS:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(f"synthetic:{relative.as_posix()}\n".encode())

            self.assertEqual(compute_model_fingerprint(root), compute_model_fingerprint(root))


if __name__ == "__main__":
    unittest.main(verbosity=2)
