from __future__ import annotations

import csv
import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.ingestion.archive import (
    ArchiveValidationError,
    inspect_archive,
    parse_csv,
)
from src.ingestion.config import ConfigurationError, load_database_settings
from src.ingestion.__main__ import _parser
from src.ingestion.loader import (
    ImportSafetyError,
    action_for_run_status,
    build_copy_statement,
    expected_check_definitions,
    run_in_transaction,
    should_process_file,
    validate_check_definitions,
)
from src.ingestion.manifest import CSV_SPECS, TableSpec


SMALL_SPEC = TableSpec("tiny.csv", "tiny", ("first", "second"))


def _csv_bytes(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _zip_with(entries: dict[str, bytes]) -> Path:
    temp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    temp.close()
    path = Path(temp.name)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


class CsvParserTests(unittest.TestCase):
    def parse(self, content: str):
        text = io.StringIO(content, newline="")
        headers, records = parse_csv(text, SMALL_SPEC)
        return headers, list(records)

    def test_simple_csv(self):
        headers, rows = self.parse("first,second\na,b\n")
        self.assertEqual(headers, ("first", "second"))
        self.assertEqual(rows, [(1, ("a", "b"))])

    def test_empty_string_is_preserved(self):
        _, rows = self.parse("first,second\na,\n")
        self.assertEqual(rows[0][1][1], "")

    def test_backslash_n_token_is_preserved(self):
        _, rows = self.parse("first,second\na,\\N\n")
        self.assertEqual(rows[0][1][1], "\\N")

    def test_null_token_is_preserved(self):
        _, rows = self.parse("first,second\na,NULL\n")
        self.assertEqual(rows[0][1][1], "NULL")

    def test_quoted_comma(self):
        _, rows = self.parse('first,second\na,"one,two"\n')
        self.assertEqual(rows[0][1][1], "one,two")

    def test_escaped_double_quote(self):
        _, rows = self.parse('first,second\na,"say ""hello"""\n')
        self.assertEqual(rows[0][1][1], 'say "hello"')

    def test_newline_inside_quoted_field_is_one_logical_record(self):
        _, rows = self.parse('first,second\na,"line one\nline two"\nb,c\n')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], 1)
        self.assertEqual(rows[0][1][1], "line one\nline two")
        self.assertEqual(rows[1][0], 2)

    def test_logical_record_count_not_physical_line_count(self):
        _, rows = self.parse('first,second\na,"x\ny\nz"\nb,c\n')
        self.assertEqual(len(rows), 2)

    def test_incorrect_header_is_rejected(self):
        with self.assertRaises(ArchiveValidationError):
            self.parse("second,first\na,b\n")

    def test_incorrect_field_count_is_rejected(self):
        _, records = parse_csv(io.StringIO("first,second\na,b,c\n"), SMALL_SPEC)
        with self.assertRaises(ArchiveValidationError):
            list(records)

    def test_unclosed_quote_is_rejected(self):
        _, records = parse_csv(io.StringIO('first,second\na,"unfinished\n'), SMALL_SPEC)
        with self.assertRaises(ArchiveValidationError):
            list(records)

    def test_invalid_utf8_is_rejected(self):
        stream = io.TextIOWrapper(io.BytesIO(b"first,second\n\xff,b\n"), encoding="utf-8")
        with self.assertRaises(ArchiveValidationError):
            parse_csv(stream, SMALL_SPEC)

    def test_nul_is_rejected_before_postgres(self):
        _, records = parse_csv(io.StringIO("first,second\na,\x00b\n"), SMALL_SPEC)
        with self.assertRaises(ArchiveValidationError):
            list(records)


class ArchiveTests(unittest.TestCase):
    def test_required_file_missing_is_rejected(self):
        path = _zip_with({"tiny.csv": _csv_bytes([["first", "second"], ["a", "b"]])})
        self.addCleanup(path.unlink, missing_ok=True)
        with self.assertRaises(ArchiveValidationError):
            inspect_archive(path)

    def test_archive_checksum_is_sha256_of_original_zip(self):
        data = _csv_bytes([["first", "second"], ["a", "b"]])
        path = _zip_with({"tiny.csv": data})
        self.addCleanup(path.unlink, missing_ok=True)
        report = inspect_archive(path, (SMALL_SPEC,))
        self.assertEqual(report.archive_sha256, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_csv_checksum_and_logical_count(self):
        data = _csv_bytes([["first", "second"], ["a", "b"], ["c", "d"]])
        path = _zip_with({"tiny.csv": data})
        self.addCleanup(path.unlink, missing_ok=True)
        file_report = inspect_archive(path, (SMALL_SPEC,)).files[0]
        self.assertEqual(file_report.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(file_report.record_count, 2)

    def test_duplicate_basename_is_rejected(self):
        data = _csv_bytes([["first", "second"]])
        path = _zip_with({"a/tiny.csv": data, "b/tiny.csv": data})
        self.addCleanup(path.unlink, missing_ok=True)
        with self.assertRaises(ArchiveValidationError):
            inspect_archive(path, (SMALL_SPEC,))


class MappingAndSafetyTests(unittest.TestCase):
    def test_no_arguments_default_to_non_load_mode(self):
        args = _parser().parse_args([])
        self.assertFalse(args.load)
        self.assertFalse(args.dry_run)

    def test_nine_file_mapping_is_explicit_and_unique(self):
        self.assertEqual(len(CSV_SPECS), 9)
        self.assertEqual(len({item.file_name for item in CSV_SPECS}), 9)
        self.assertEqual(len({item.table_name for item in CSV_SPECS}), 9)
        self.assertEqual(
            {item.file_name: item.table_name for item in CSV_SPECS}["olist_orders_dataset.csv"],
            "olist_orders_dataset",
        )

    def test_copy_statement_uses_reviewed_identifiers_and_adapted_rows(self):
        statement = repr(build_copy_statement(CSV_SPECS[0]))
        self.assertIn("Identifier('raw', 'olist_customers_dataset')", statement)
        self.assertIn("Identifier('source_file_id')", statement)
        self.assertIn("Identifier('customer_id')", statement)
        self.assertIn("SQL(') FROM STDIN')", statement)
        self.assertNotIn("FORMAT CSV", statement)
        self.assertNotIn("DELIMITER", statement)
        self.assertNotIn("NULL", statement)

    def test_check_definitions_require_exact_expected_set(self):
        expected = expected_check_definitions()
        validate_check_definitions({key: list(value) for key, value in expected.items()})
        changed = {key: list(value) for key, value in expected.items()}
        changed["import_run"][0] = "CHECK ((archive_sha256 IS NOT NULL))"
        with self.assertRaises(ImportSafetyError):
            validate_check_definitions(changed)
        extra = {key: list(value) for key, value in expected.items()}
        extra["source_file"].append("CHECK ((source_file_name <> ''::text))")
        with self.assertRaises(ImportSafetyError):
            validate_check_definitions(extra)

    def test_completed_run_is_a_noop(self):
        self.assertEqual(action_for_run_status("succeeded"), "already_succeeded")

    def test_incomplete_run_requires_validation_before_resume(self):
        for status in ("running", "partial", "failed"):
            with self.subTest(status=status):
                self.assertEqual(action_for_run_status(status), "resume_after_validation")

    def test_file_idempotency_skips_completed_and_retries_only_safe_states(self):
        for status in ("loaded", "skipped"):
            self.assertFalse(should_process_file(status))
        for status in ("pending", "failed"):
            self.assertTrue(should_process_file(status))
        with self.assertRaises(ImportSafetyError):
            should_process_file("loading")

    def test_unknown_or_loading_state_is_rejected(self):
        with self.assertRaises(ImportSafetyError):
            action_for_run_status("unexpected")
        with self.assertRaises(ImportSafetyError):
            action_for_run_status("loading")

    def test_database_config_refuses_a_different_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "POSTGRES_DB=some_other_db\nPOSTGRES_USER=test\nPOSTGRES_PASSWORD=dummy\n",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigurationError):
                load_database_settings(path)

    def test_database_config_loads_expected_target(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "POSTGRES_DB=olist_db\nPOSTGRES_USER=test_user\nPOSTGRES_PASSWORD=dummy-secret\n",
                encoding="utf-8",
            )
            settings = load_database_settings(path)
            self.assertEqual(settings.dbname, "olist_db")
            self.assertEqual(settings.host, "127.0.0.1")
            self.assertEqual(settings.port, 5432)
            self.assertEqual(settings.password, "dummy-secret")

    def test_database_config_accepts_only_loopback_hosts(self):
        for host in ("127.0.0.1", "localhost", "::1"):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / ".env"
                path.write_text(
                    "POSTGRES_DB=olist_db\nPOSTGRES_USER=test\nPOSTGRES_PASSWORD=dummy\n",
                    encoding="utf-8",
                )
                with patch.dict("os.environ", {"POSTGRES_HOST": host}):
                    self.assertEqual(load_database_settings(path).host, host)

    def test_database_config_rejects_external_host_without_echoing_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "POSTGRES_DB=olist_db\nPOSTGRES_USER=test\nPOSTGRES_PASSWORD=dummy\n",
                encoding="utf-8",
            )
            with patch.dict("os.environ", {"POSTGRES_HOST": "db.example.invalid"}):
                with self.assertRaises(ConfigurationError) as context:
                    load_database_settings(path)
            self.assertNotIn("db.example.invalid", str(context.exception))

    def test_file_transaction_rolls_back_on_exception(self):
        events: list[str] = []

        class Transaction:
            def __enter__(self):
                events.append("begin")

            def __exit__(self, exc_type, _exc, _traceback):
                events.append("rollback" if exc_type else "commit")
                return False

        class Connection:
            def transaction(self):
                return Transaction()

        def fail():
            events.append("copy_started")
            raise RuntimeError("synthetic failure")

        with self.assertRaises(RuntimeError):
            run_in_transaction(Connection(), fail)  # type: ignore[arg-type]
        self.assertEqual(events, ["begin", "copy_started", "rollback"])


if __name__ == "__main__":
    unittest.main()
