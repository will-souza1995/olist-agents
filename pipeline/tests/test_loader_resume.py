"""Isolated unit coverage for RAW load resume/idempotency decisions.

These tests fake the database interface so no permanent PostgreSQL table is
written. The separate opt-in integration test continues to cover real COPY.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from src.ingestion.archive import ArchiveFileReport, ArchiveReport
from src.ingestion.config import DatabaseSettings
from src.ingestion.loader import (
    FileLoadResult,
    ImportSafetyError,
    _copy_source_file,
    _validate_completed_run,
    _verify_registered_source,
    load_archive,
    run_in_transaction,
)
from src.ingestion.manifest import CSV_SPECS


class FakeCursor:
    def __init__(self, database: "FakeDatabase"):
        self.database = database
        self.one = None
        self.many = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, params=None):
        statement = str(query)
        self.database.queries.append((statement, params))
        self.one = None
        self.many = []
        if "SELECT run_id, run_status FROM raw.import_run" in statement:
            self.one = (
                self.database.completed
                if "run_status = 'succeeded'" in statement
                else self.database.previous
            )
        elif "SELECT run_status, expected_file_count" in statement:
            self.one = self.database.run_summary
        elif "SELECT source_file_name, source_file_id" in statement:
            self.many = self.database.run_states
        elif "SELECT source_file_id, source_record_count" in statement:
            self.one = self.database.existing_source
        elif "SELECT source_file_name, source_sha256" in statement:
            self.one = self.database.registered_source
        elif "SELECT count(*) FROM raw.import_file_run" in statement:
            self.one = self.database.audit_successes
        elif "SELECT source_file_id FROM raw.source_file" in statement:
            self.one = self.database.source_by_name
        elif "INSERT INTO raw.import_run" in statement:
            self.one = (self.database.new_run_id,)
        elif "UPDATE raw.import_run" in statement:
            self.database.run_updates.append(params)

    def executemany(self, query, parameters):
        self.database.queries.append((str(query), parameters))

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many

    def copy(self, *_args, **_kwargs):
        raise AssertionError("Reuse/idempotency path must not open COPY.")


class FakeDatabase:
    def __init__(self):
        self.completed = None
        self.previous = None
        self.run_summary = None
        self.run_states = []
        self.existing_source = None
        self.registered_source = None
        self.audit_successes = (0,)
        self.source_by_name = None
        self.new_run_id = 501
        self.queries = []
        self.run_updates = []
        self.transaction_commits = 0
        self.transaction_rollbacks = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return FakeCursor(self)

    @contextmanager
    def transaction(self):
        try:
            yield
        except Exception:
            self.transaction_rollbacks += 1
            raise
        else:
            self.transaction_commits += 1


def _build_report(directory: str, file_count: int = 1):
    archive_path = Path(directory) / "fixture.zip"
    with ZipFile(archive_path, "w"):
        pass
    file_reports = tuple(
        ArchiveFileReport(
            file_name=spec.file_name,
            member_name=spec.file_name,
            table_name=spec.table_name,
            headers=spec.columns,
            record_count=index + 3,
            sha256=f"{index + 1:064x}",
            uncompressed_size_bytes=100 + index,
        )
        for index, spec in enumerate(CSV_SPECS[:file_count])
    )
    return ArchiveReport("fixture.zip", archive_path, "f" * 64, file_reports)


def _settings():
    return DatabaseSettings(
        host="127.0.0.1", port=5432, dbname="olist_db", user="test", password="dummy"
    )


class ResumeValidationTests(unittest.TestCase):
    def _validate_one(self, status: str):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory)
            item = report.files[0]
            loaded = item.record_count if status == "loaded" else 0
            db = FakeDatabase()
            db.run_summary = (
                "succeeded" if status == "skipped" else "running",
                1,
                item.record_count,
                loaded,
            )
            db.run_states = [(
                item.file_name,
                77 if status in {"loaded", "skipped"} else None,
                item.sha256,
                status,
                item.record_count,
                loaded,
            )]
            if status == "failed":
                db.source_by_name = None
            return report, item, db

    def test_pending_failed_loaded_and_skipped_states_are_classified(self):
        for status in ("pending", "failed", "loaded", "skipped"):
            with self.subTest(status=status):
                report, _item, db = self._validate_one(status)
                with patch("src.ingestion.loader._verify_registered_source") as verify:
                    results = _validate_completed_run(db, 8, report.files)
                self.assertEqual(results[0].status, status)
                self.assertEqual(verify.call_count, int(status in {"loaded", "skipped"}))

    def test_failed_state_with_reusable_source_requires_prior_loaded_audit(self):
        report, item, db = self._validate_one("failed")
        db.source_by_name = (77,)
        with patch("src.ingestion.loader._verify_registered_source") as verify:
            result = _validate_completed_run(db, 8, report.files)
        self.assertEqual(result[0].status, "failed")
        verify.assert_called_once_with(db, item, 77)

    def test_inconsistent_loaded_count_is_refused(self):
        report, item, db = self._validate_one("loaded")
        db.run_states[0] = (
            item.file_name, 77, item.sha256, "loaded", item.record_count,
            item.record_count - 1,
        )
        with patch("src.ingestion.loader._verify_registered_source"):
            with self.assertRaises(ImportSafetyError):
                _validate_completed_run(db, 8, report.files)

    def test_committed_loading_state_is_refused(self):
        report, item, db = self._validate_one("pending")
        db.run_states[0] = (
            item.file_name, None, item.sha256, "loading", item.record_count, 0
        )
        with self.assertRaises(ImportSafetyError):
            _validate_completed_run(db, 8, report.files)

    def test_running_run_allows_stale_aggregate_after_file_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory, file_count=2)
            first, second = report.files
            db = FakeDatabase()
            db.run_summary = (
                "running", 2, first.record_count + second.record_count, 0
            )
            db.run_states = [
                (
                    first.file_name, 77, first.sha256, "loaded",
                    first.record_count, first.record_count,
                ),
                (
                    second.file_name, None, second.sha256, "pending",
                    second.record_count, 0,
                ),
            ]
            with patch("src.ingestion.loader._verify_registered_source"):
                states = _validate_completed_run(db, 8, report.files)
        self.assertEqual([item.status for item in states], ["loaded", "pending"])

    def test_succeeded_run_with_pending_file_is_inconsistent(self):
        report, item, db = self._validate_one("pending")
        db.run_summary = ("succeeded", 1, item.record_count, 0)
        with self.assertRaises(ImportSafetyError):
            _validate_completed_run(db, 8, report.files)

    def test_partial_run_requires_both_success_and_failure(self):
        report, item, db = self._validate_one("loaded")
        db.run_summary = (
            "partial", 1, item.record_count, item.record_count
        )
        with patch("src.ingestion.loader._verify_registered_source"):
            with self.assertRaises(ImportSafetyError):
                _validate_completed_run(db, 8, report.files)


class ExistingSourceTests(unittest.TestCase):
    def _source_database(self, item: ArchiveFileReport):
        db = FakeDatabase()
        db.existing_source = (77, item.record_count)
        db.registered_source = (
            item.file_name, item.sha256 + "  ", item.record_count,
            "UTF-8", ",", list(item.headers), item.uncompressed_size_bytes,
        )
        db.audit_successes = (1,)
        return db

    def test_correctly_audited_source_is_skipped_without_copy_or_duplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            item = _build_report(directory).files[0]
            db = self._source_database(item)
            with patch("src.ingestion.loader._raw_table_count", return_value=item.record_count):
                result = _copy_source_file(db, None, item, 10)  # type: ignore[arg-type]
            self.assertEqual(result.status, "skipped")
            self.assertEqual(result.loaded_records, 0)
            statements = [statement for statement, _ in db.queries]
            self.assertFalse(any("INSERT INTO raw.source_file" in q for q in statements))
            self.assertFalse(any("loaded_record_count = %s" in q and "COPY" in q for q in statements))
            self.assertTrue(any("run_status = 'skipped'" in q for q in statements))

    def test_raw_count_mismatch_rolls_back_and_is_not_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            item = _build_report(directory).files[0]
            db = self._source_database(item)
            with patch("src.ingestion.loader._raw_table_count", return_value=item.record_count - 1):
                with self.assertRaises(ImportSafetyError):
                    run_in_transaction(
                        db,
                        lambda: _copy_source_file(db, None, item, 10),  # type: ignore[arg-type]
                    )
            self.assertEqual(db.transaction_rollbacks, 1)
            self.assertFalse(any("run_status = 'skipped'" in q for q, _ in db.queries))

    def test_missing_loaded_audit_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            item = _build_report(directory).files[0]
            db = self._source_database(item)
            db.audit_successes = (0,)
            with patch("src.ingestion.loader._raw_table_count", return_value=item.record_count):
                with self.assertRaises(ImportSafetyError):
                    _copy_source_file(db, None, item, 10)  # type: ignore[arg-type]

    def test_checksum_mismatch_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            item = _build_report(directory).files[0]
            db = self._source_database(item)
            db.registered_source = (
                item.file_name, "0" * 64, item.record_count,
                "UTF-8", ",", list(item.headers), item.uncompressed_size_bytes,
            )
            with patch("src.ingestion.loader._raw_table_count", return_value=item.record_count):
                with self.assertRaises(ImportSafetyError):
                    _copy_source_file(db, None, item, 10)  # type: ignore[arg-type]


class LoadArchiveFlowTests(unittest.TestCase):
    def _call(self, report, db, copy_side_effect=None, validate_result=None,
              validate_error=None, record_failure=None):
        from src.ingestion import loader

        patches = [
            patch.object(loader, "inspect_archive", return_value=report),
            patch.object(loader.psycopg, "connect", return_value=db),
            patch.object(loader, "_verify_target_database"),
            patch.object(loader, "_copy_source_file", side_effect=copy_side_effect),
            patch.object(loader, "_record_file_failure", side_effect=record_failure),
        ]
        with patches[0], patches[1], patches[2], patches[3] as copy_mock, patches[4] as failure_mock:
            if validate_error is not None:
                validator = patch.object(loader, "_validate_completed_run", side_effect=validate_error)
            else:
                validator = patch.object(loader, "_validate_completed_run", return_value=validate_result or ())
            with validator as validation_mock:
                result = load_archive(report, _settings())
        return result, copy_mock, failure_mock, validation_mock

    def test_two_identical_archive_executions_second_is_audited_noop(self):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory)
            db = FakeDatabase()
            db.completed = (91, "succeeded")
            result, copy, _failure, validate = self._call(
                report,
                db,
                copy_side_effect=AssertionError("second execution must not COPY"),
                validate_result=(FileLoadResult(
                    report.files[0].file_name, "loaded", report.files[0].record_count,
                    report.files[0].record_count,
                ),),
            )
            self.assertTrue(result.already_succeeded)
            self.assertEqual(result.run_id, 91)
            copy.assert_not_called()
            validate.assert_called_once()
            second_result, second_copy, _second_failure, second_validate = self._call(
                report,
                db,
                copy_side_effect=AssertionError("repeated ZIP must not COPY"),
                validate_result=(FileLoadResult(
                    report.files[0].file_name, "loaded", report.files[0].record_count,
                    report.files[0].record_count,
                ),),
            )
            self.assertTrue(second_result.already_succeeded)
            second_copy.assert_not_called()
            second_validate.assert_called_once()
            self.assertFalse(any("INSERT INTO" in q or "UPDATE raw." in q for q, _ in db.queries))

    def test_interrupted_run_resumes_only_pending_and_failed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory, file_count=4)
            db = FakeDatabase()
            db.previous = (92, "partial")
            states = tuple(
                FileLoadResult(item.file_name, status, item.record_count, loaded)
                for item, status, loaded in zip(
                    report.files,
                    ("loaded", "skipped", "pending", "failed"),
                    (report.files[0].record_count, 0, 0, 0),
                )
            )

            def copy_file(_conn, _archive, item, run_id):
                self.assertEqual(run_id, 92)
                if item.file_name == report.files[2].file_name:
                    return FileLoadResult(item.file_name, "loaded", item.record_count, item.record_count)
                return FileLoadResult(item.file_name, "skipped", item.record_count, 0)

            result, copy, failure, _validate = self._call(
                report, db, copy_side_effect=copy_file, validate_result=states
            )
            self.assertEqual(result.status, "succeeded")
            self.assertEqual([call.args[2].file_name for call in copy.call_args_list], [
                report.files[2].file_name, report.files[3].file_name,
            ])
            failure.assert_not_called()
            self.assertTrue(db.run_updates)
            self.assertEqual(db.run_updates[-1][0], "succeeded")

    def test_partial_failure_is_audited_and_does_not_erase_successful_file(self):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory, file_count=2)
            db = FakeDatabase()

            def copy_file(_conn, _archive, item, _run_id):
                if item.file_name == report.files[0].file_name:
                    return FileLoadResult(item.file_name, "loaded", item.record_count, item.record_count)
                raise RuntimeError("synthetic file failure")

            result, copy, failure, _validate = self._call(
                report, db, copy_side_effect=copy_file, record_failure=lambda *_args: None
            )
            self.assertEqual(result.status, "partial")
            self.assertEqual([item.status for item in result.files], ["loaded", "failed"])
            self.assertEqual(db.transaction_rollbacks, 1)
            self.assertEqual(db.run_updates[-1][0], "partial")
            failure.assert_called_once()
            self.assertEqual(copy.call_count, 2)

    def test_inconsistent_audit_stops_resume_before_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            report = _build_report(directory)
            db = FakeDatabase()
            db.previous = (93, "running")
            with self.assertRaises(ImportSafetyError):
                self._call(
                    report,
                    db,
                    copy_side_effect=AssertionError("inconsistent audit must not COPY"),
                    validate_error=ImportSafetyError("synthetic audit mismatch"),
                )
            self.assertEqual(db.transaction_commits, 0)
            self.assertFalse(any("INSERT INTO" in q or "UPDATE raw." in q for q, _ in db.queries))


if __name__ == "__main__":
    unittest.main()
