from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from src.ingestion.manifest import CSV_SPECS
from src.transformation import RULES_BY_TABLE, StagingRecord, transform_record
from src.transformation_runner import (
    BatchPlan,
    BatchState,
    CheckpointConsistencyError,
    CommitOutcomeUnknown,
    FileState,
    RawFile,
    RawSnapshot,
    RawToStagingOrchestrator,
    RunState,
    SourceSnapshotError,
    VersionConflictError,
    compute_code_fingerprint,
    compute_contract_checksum,
    make_batch_plan,
    make_divisible_batch_plan,
    pending_policy_error_code,
    persist_checkpoint_plan,
    validate_batch_ranges,
    validate_divisible_batch_plan,
)


def _raw_values(table_name: str, updates: dict[str, str] | None = None) -> dict[str, str]:
    values: dict[str, str] = {}
    for column, rule in RULES_BY_TABLE[table_name].items():
        if rule.kind in {"integer", "smallint"}:
            values[column] = "1"
        elif rule.kind == "numeric":
            values[column] = "-23.55000000000000000000" if column.endswith("_lat") else (
                "-46.63000000000000000000" if column.endswith("_lng") else "12.34"
            )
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


class FakeTransformStore:
    """Transactional in-memory store that models the runner's storage contract."""

    def __init__(self, counts: dict[str, int] | None = None,
                 updates: dict[tuple[str, int], dict[str, str]] | None = None):
        counts = counts or {}
        updates = updates or {}
        self.snapshot = RawSnapshot(
            raw_import_run_id=73,
            archive_sha256="a" * 64,
            expected_file_count=len(CSV_SPECS),
            source_record_count=0,
            files=(),
        )
        files = []
        self.raw_rows: dict[int, list[tuple[object, ...]]] = {}
        for index, spec in enumerate(CSV_SPECS, start=1):
            source_id = 1000 + index
            count = counts.get(spec.table_name, 2)
            file = RawFile(spec.file_name, spec.table_name, source_id, f"{index:064x}", count)
            files.append(file)
            rows = []
            for row_number in range(1, count + 1):
                values = _raw_values(spec.table_name, updates.get((spec.table_name, row_number)))
                rows.append((source_id, row_number, *(values[col] for col in spec.columns)))
            self.raw_rows[source_id] = rows
        self.snapshot = replace(
            self.snapshot,
            source_record_count=sum(file.record_count for file in files),
            files=tuple(files),
        )
        self.runs: dict[int, RunState] = {}
        self.files: dict[tuple[int, int], FileState] = {}
        self.batches: dict[tuple[int, int, int], BatchState] = {}
        self.staged: dict[tuple[str, int, int], StagingRecord] = {}
        self.next_run_id = 1
        self.locked = False
        self.fail_after_insert = False
        self.fail_before_checkpoint = False
        self.uncertain_after_commit = False
        self._commit_outcome_pending = False

    def transaction(self):
        @contextmanager
        def _tx():
            state = deepcopy((self.runs, self.files, self.batches, self.staged, self.next_run_id))
            try:
                yield
            except BaseException:
                self.runs, self.files, self.batches, self.staged, self.next_run_id = state
                raise
            else:
                if self._commit_outcome_pending:
                    self._commit_outcome_pending = False
                    raise RuntimeError("synthetic connection loss at commit response")
        return _tx()

    def acquire_run_lock(self, _raw_import_run_id: int):
        if self.locked:
            raise AssertionError("concurrent runner did not serialize")
        self.locked = True

    def release_run_lock(self, _raw_import_run_id: int):
        self.locked = False

    def load_raw_snapshot(self, raw_import_run_id: int):
        if raw_import_run_id != self.snapshot.raw_import_run_id:
            raise SourceSnapshotError("wrong test run")
        for file in self.snapshot.files:
            if len(self.raw_rows[file.source_file_id]) != file.record_count:
                raise SourceSnapshotError("raw count mismatch")
        return self.snapshot

    def list_runs(self, raw_import_run_id: int):
        return [r for r in self.runs.values() if r.raw_import_run_id == raw_import_run_id]

    def create_run(self, snapshot, contract_sha256, code_fingerprint):
        run_id = self.next_run_id
        self.next_run_id += 1
        self.runs[run_id] = RunState(
            run_id, snapshot.raw_import_run_id, snapshot.archive_sha256,
            contract_sha256, code_fingerprint, "running", 1,
            snapshot.expected_file_count, snapshot.source_record_count,
            0, 0, 0, 0, None, None,
        )
        return run_id

    def start_existing_run(self, transform_run_id):
        run = self.runs[transform_run_id]
        self.runs[transform_run_id] = replace(
            run, run_status="running", attempt_count=run.attempt_count + 1,
            failure_class=None, error_code=None,
        )

    def ensure_file_rows(self, transform_run_id, snapshot):
        for file in snapshot.files:
            key = (transform_run_id, file.source_file_id)
            self.files.setdefault(key, FileState(
                transform_run_id, file.source_file_id, file.file_name, file.sha256,
                file.table_name, "pending", 0, file.record_count, 0, 0, 0, 0,
            ))

    def get_file_rows(self, transform_run_id):
        return [state for (run_id, _), state in self.files.items() if run_id == transform_run_id]

    def ensure_batch_rows(self, transform_run_id, file, plans):
        for plan in plans:
            key = (transform_run_id, file.source_file_id, plan.batch_number)
            self.batches.setdefault(key, BatchState(
                plan.batch_number, plan.source_row_start, plan.source_row_end,
                plan.expected_count, 0, 0, 0, 0, "pending", 0, None, None,
            ))

    def replace_batch_rows(self, transform_run_id, file, plans):
        existing = self.get_batch_rows(transform_run_id, file.source_file_id)
        if any(batch.batch_status in {"committed", "running"} for batch in existing):
            raise CheckpointConsistencyError("unsafe replacement in test store")
        if self.stage_status_counts(file):
            raise CheckpointConsistencyError("staged rows exist in test store")
        for key in [key for key in self.batches
                    if key[0] == transform_run_id and key[1] == file.source_file_id]:
            del self.batches[key]
        self.ensure_batch_rows(transform_run_id, file, plans)

    def get_batch_rows(self, transform_run_id, source_file_id):
        return sorted(
            [state for (run_id, file_id, _), state in self.batches.items()
             if run_id == transform_run_id and file_id == source_file_id],
            key=lambda state: state.batch_number,
        )

    def stage_status_counts(self, file, row_start=None, row_end=None):
        counts: dict[str, int] = {}
        for (table, source_id, row_number), record in self.staged.items():
            if table != file.table_name or source_id != file.source_file_id:
                continue
            if row_start is not None and not row_start <= row_number <= row_end:
                continue
            counts[record.validation_status] = counts.get(record.validation_status, 0) + 1
        return counts

    def raw_batch(self, file, row_start, row_end):
        return [row for row in self.raw_rows[file.source_file_id] if row_start <= row[1] <= row_end]

    def start_file(self, transform_run_id, file):
        key = (transform_run_id, file.source_file_id)
        state = self.files[key]
        self.files[key] = replace(
            state, file_status="running", attempt_count=state.attempt_count + 1,
            failure_class=None, error_code=None,
        )

    def start_batch(self, transform_run_id, source_file_id, batch_number):
        key = (transform_run_id, source_file_id, batch_number)
        state = self.batches[key]
        self.batches[key] = replace(
            state, batch_status="running", attempt_count=state.attempt_count + 1,
            failure_class=None, error_code=None,
        )

    def insert_staging_records(self, records):
        for record in records:
            key = (record.table_name, record.source_file_id, record.source_row_number)
            if key in self.staged:
                raise CheckpointConsistencyError("duplicate staging key")
            self.staged[key] = record
        if self.fail_after_insert:
            self.fail_after_insert = False
            raise RuntimeError("synthetic failure after INSERT before checkpoint")

    def commit_batch(self, transform_run_id, source_file_id, batch_number,
                     processed, valid, warning, invalid):
        if self.fail_before_checkpoint:
            self.fail_before_checkpoint = False
            raise RuntimeError("synthetic failure before checkpoint UPDATE")
        key = (transform_run_id, source_file_id, batch_number)
        state = self.batches[key]
        self.batches[key] = replace(
            state, batch_status="committed", processed_count=processed,
            valid_count=valid, warning_count=warning, invalid_count=invalid,
        )
        if self.uncertain_after_commit:
            self.uncertain_after_commit = False
            self._commit_outcome_pending = True

    def fail_batch(self, transform_run_id, source_file_id, batch_number, failure_class, error_code):
        key = (transform_run_id, source_file_id, batch_number)
        state = self.batches[key]
        self.batches[key] = replace(
            state, batch_status="failed", attempt_count=state.attempt_count + 1,
            failure_class=failure_class, error_code=error_code,
        )

    def finish_file(self, transform_run_id, file, status, counts, failure_class, error_code):
        key = (transform_run_id, file.source_file_id)
        self.files[key] = replace(
            self.files[key], file_status=status, processed_count=counts["processed"],
            valid_count=counts["valid"], warning_count=counts["warning"],
            invalid_count=counts["invalid"], failure_class=failure_class, error_code=error_code,
        )

    def finish_run(self, transform_run_id, status, counts, failure_class, error_code):
        self.runs[transform_run_id] = replace(
            self.runs[transform_run_id], run_status=status,
            processed_count=counts["processed"], valid_count=counts["valid"],
            warning_count=counts["warning"], invalid_count=counts["invalid"],
            failure_class=failure_class, error_code=error_code,
        )


def _project_root() -> Path:
    root = Path(__file__).resolve().parents[1]
    for path in (
        root / "docs/data-quality/mission-017-staging-data-contract.md",
        root / "docs/data-quality/mission-018-transform-design.md",
    ):
        path.parent.mkdir(parents=True, exist_ok=True) if False else None
    return root


class FingerprintTests(unittest.TestCase):
    def test_local_uncommitted_source_change_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src").mkdir()
            source = root / "src/transform.py"
            source.write_text("value = 1\n", encoding="utf-8")
            first = compute_code_fingerprint(root)
            source.write_text("value = 2\n", encoding="utf-8")
            self.assertNotEqual(first, compute_code_fingerprint(root))

    def test_contract_document_change_changes_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in (
                root / "docs/data-quality/mission-017-staging-data-contract.md",
                root / "docs/data-quality/mission-018-transform-design.md",
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("approved rule\n", encoding="utf-8")
            first = compute_contract_checksum(root)
            (root / "docs/data-quality/mission-018-transform-design.md").write_text(
                "changed rule\n", encoding="utf-8"
            )
            self.assertNotEqual(first, compute_contract_checksum(root))


class RangeValidationTests(unittest.TestCase):
    def test_batch_plan_has_full_and_short_final_batch(self):
        self.assertEqual(
            make_batch_plan(5, 2),
            (BatchPlan(1, 1, 2, 2), BatchPlan(2, 3, 4, 2), BatchPlan(3, 5, 5, 1)),
        )

    def test_empty_source_has_no_batches(self):
        self.assertEqual(make_batch_plan(0, 5), ())
        validate_batch_ranges((), 0)

    def test_gap_and_overlap_are_refused(self):
        with self.assertRaisesRegex(CheckpointConsistencyError, "lacuna"):
            validate_batch_ranges((BatchPlan(1, 1, 2, 2), BatchPlan(2, 4, 5, 2)), 5)
        with self.assertRaisesRegex(CheckpointConsistencyError, "sobrepõem"):
            validate_batch_ranges((BatchPlan(1, 1, 3, 3), BatchPlan(2, 3, 4, 2)), 4)

    def test_one_pending_row_splits_neighbors_and_keeps_contiguous_coverage(self):
        plans = make_divisible_batch_plan(10, 5, (3,))
        self.assertEqual(
            plans,
            (BatchPlan(1, 1, 2, 2), BatchPlan(2, 3, 3, 1),
             BatchPlan(3, 4, 8, 5), BatchPlan(4, 9, 10, 2)),
        )
        validate_divisible_batch_plan(plans, 10, 5, (3,))

    def test_consecutive_and_separated_pending_rows_are_individual(self):
        for pending in ((2, 3), (2, 5, 7)):
            with self.subTest(pending=pending):
                plans = make_divisible_batch_plan(8, 8, pending)
                self.assertEqual(
                    [(p.source_row_start, p.source_row_end) for p in plans if p.expected_count == 1
                     and p.source_row_start in pending],
                    [(row, row) for row in pending],
                )
                validate_divisible_batch_plan(plans, 8, 8, pending)

    def test_no_pending_rows_preserves_regular_plan_and_empty_source(self):
        self.assertEqual(make_divisible_batch_plan(7, 3, ()), make_batch_plan(7, 3))
        self.assertEqual(make_divisible_batch_plan(0, 3, ()), ())

    def test_pending_plan_is_deterministic_and_changes_with_classification(self):
        self.assertEqual(make_divisible_batch_plan(8, 4, (2, 7)),
                         make_divisible_batch_plan(8, 4, (2, 7)))
        self.assertNotEqual(make_divisible_batch_plan(8, 4, (2,)),
                            make_divisible_batch_plan(8, 4, (3,)))

    def test_duplicate_unsorted_or_out_of_range_pending_rows_are_refused(self):
        for pending in ((3, 2), (2, 2), (0,), (4,)):
            with self.subTest(pending=pending):
                with self.assertRaises(CheckpointConsistencyError):
                    make_divisible_batch_plan(3, 2, pending)

    def test_pending_error_codes_are_stable_and_do_not_include_source_values(self):
        self.assertEqual(pending_policy_error_code("unknown_order_status_missing_timestamp"),
                         "pending_unknown_order_status_missing_timestamp")
        self.assertEqual(pending_policy_error_code("scientific_notation_grammar"),
                         "pending_scientific_notation_grammar")
        self.assertEqual(pending_policy_error_code("unexpected secret personal text"),
                         "pending_transformation_policy")


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "src").mkdir()
        (self.root / "src/fixture.py").write_text("x = 1\n", encoding="utf-8")
        for rel in (
            "docs/data-quality/mission-017-staging-data-contract.md",
            "docs/data-quality/mission-018-transform-design.md",
        ):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("approved fixture contract\n", encoding="utf-8")
        self.store = FakeTransformStore()

    def _runner(self, batch_size=2):
        return RawToStagingOrchestrator(self.store, root=self.root, batch_size=batch_size)

    def test_variable_plan_replaces_only_uncommitted_empty_checkpoints(self):
        file = next(file for file in self.store.snapshot.files
                    if file.table_name == "olist_orders_dataset")
        self.store.ensure_batch_rows(55, file, make_batch_plan(file.record_count, 3))
        variable = make_divisible_batch_plan(file.record_count, 3, (2,))
        persist_checkpoint_plan(self.store, 55, file, variable)
        self.assertEqual(
            [(batch.source_row_start, batch.source_row_end)
             for batch in self.store.get_batch_rows(55, file.source_file_id)],
            [(1, 1), (2, 2)],
        )

    def test_variable_plan_refuses_replacement_after_commit_or_staging(self):
        file = next(file for file in self.store.snapshot.files
                    if file.table_name == "olist_customers_dataset")
        self.store.ensure_batch_rows(56, file, make_batch_plan(file.record_count, 2))
        key = (56, file.source_file_id, 1)
        self.store.batches[key] = replace(
            self.store.batches[key], batch_status="committed", processed_count=2,
            valid_count=2,
        )
        with self.assertRaises(CheckpointConsistencyError):
            persist_checkpoint_plan(
                self.store, 56, file,
                make_divisible_batch_plan(file.record_count, 2, (2,)),
            )

        other_file = next(file for file in self.store.snapshot.files
                          if file.table_name == "olist_order_items_dataset")
        self.store.ensure_batch_rows(57, other_file, make_batch_plan(other_file.record_count, 2))
        spec = next(spec for spec in CSV_SPECS if spec.table_name == other_file.table_name)
        raw_row = self.store.raw_rows[other_file.source_file_id][0]
        record = transform_record(
            other_file.table_name,
            dict(zip(spec.columns, raw_row[2:], strict=True)),
            other_file.source_file_id,
            int(raw_row[1]),
        )
        self.store.staged[(record.table_name, record.source_file_id, record.source_row_number)] = record
        with self.assertRaises(CheckpointConsistencyError):
            persist_checkpoint_plan(
                self.store, 57, other_file,
                make_divisible_batch_plan(other_file.record_count, 2, (1,)),
            )

    def test_complete_and_short_final_batches_are_checkpointed_atomically(self):
        self.store = FakeTransformStore(counts={"olist_customers_dataset": 5})
        result = self._runner(batch_size=2).run(73)
        first = next(file for file in result.files if file.table_name == "olist_customers_dataset")
        batches = self.store.get_batch_rows(result.transform_run_id, self.store.snapshot.files[0].source_file_id)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual((first.processed_count, first.valid_count), (5, 5))
        self.assertEqual([batch.expected_count for batch in batches], [2, 2, 1])
        self.assertTrue(all(batch.batch_status == "committed" for batch in batches))
        self.assertEqual(len(self.store.staged), self.store.snapshot.source_record_count)

    def test_idempotent_second_execution_is_noop(self):
        first = self._runner().run(73)
        staged_before = len(self.store.staged)
        second = self._runner().run(73)
        self.assertEqual(first.status, "succeeded")
        self.assertTrue(second.already_succeeded)
        self.assertEqual(second.transform_run_id, first.transform_run_id)
        self.assertEqual(len(self.store.staged), staged_before)

    def test_failure_after_insert_rolls_back_rows_and_resumes_safely(self):
        self.store.fail_after_insert = True
        first = self._runner().run(73)
        customer_file = self.store.snapshot.files[0]
        checkpoint = self.store.get_batch_rows(first.transform_run_id, customer_file.source_file_id)[0]
        self.assertEqual(first.status, "failed")
        self.assertEqual(checkpoint.batch_status, "failed")
        self.assertEqual(self.store.stage_status_counts(customer_file), {})
        resumed = self._runner().run(73)
        self.assertEqual(resumed.status, "succeeded")
        self.assertEqual(len(self.store.staged), self.store.snapshot.source_record_count)

    def test_failure_before_checkpoint_rolls_back_insert_and_checkpoint_together(self):
        self.store.fail_before_checkpoint = True
        result = self._runner().run(73)
        customer_file = self.store.snapshot.files[0]
        batch = self.store.get_batch_rows(result.transform_run_id, customer_file.source_file_id)[0]
        self.assertEqual(batch.batch_status, "failed")
        self.assertEqual(batch.processed_count, 0)
        self.assertEqual(self.store.stage_status_counts(customer_file), {})

    def test_commit_response_loss_reconciles_without_resending(self):
        self.store.uncertain_after_commit = True
        with self.assertRaises(CommitOutcomeUnknown):
            self._runner().run(73)
        customer_file = self.store.snapshot.files[0]
        committed = self.store.get_batch_rows(1, customer_file.source_file_id)[0]
        self.assertEqual(committed.batch_status, "committed")
        first_batch_keys = {
            key for key in self.store.staged
            if key[0] == customer_file.table_name
            and key[1] == customer_file.source_file_id
            and committed.source_row_start <= key[2] <= committed.source_row_end
        }
        self.assertEqual(len(first_batch_keys), committed.expected_count)
        resumed = self._runner().run(73)
        self.assertEqual(resumed.status, "succeeded")
        self.assertTrue(first_batch_keys.issubset(self.store.staged))
        self.assertEqual(len(self.store.staged), self.store.snapshot.source_record_count)

    def test_staging_and_checkpoint_are_both_restored_when_batch_transaction_fails(self):
        self.store.fail_after_insert = True
        result = self._runner().run(73)
        customer_file = self.store.snapshot.files[0]
        batch = self.store.get_batch_rows(result.transform_run_id, customer_file.source_file_id)[0]
        self.assertEqual(self.store.stage_status_counts(customer_file), {})
        self.assertEqual(batch.batch_status, "failed")
        self.assertNotEqual(batch.batch_status, "committed")

    def test_changed_code_is_refused_when_staging_is_occupied(self):
        completed = self._runner().run(73)
        (self.root / "src/fixture.py").write_text("x = 2\n", encoding="utf-8")
        with self.assertRaises(VersionConflictError):
            self._runner().run(73)
        self.assertEqual(self.store.runs[completed.transform_run_id].run_status, "succeeded")

    def test_changed_contract_is_refused_when_staging_is_occupied(self):
        self._runner().run(73)
        contract = self.root / "docs/data-quality/mission-017-staging-data-contract.md"
        contract.write_text("changed approved fixture contract\n", encoding="utf-8")
        with self.assertRaises(VersionConflictError):
            self._runner().run(73)

    def test_warning_and_invalid_records_are_kept_with_valid_rows_in_same_batch(self):
        updates = {
            ("olist_orders_dataset", 1): {
                "order_status": "delivered", "order_approved_at": "",
            },
            ("olist_orders_dataset", 2): {
                "order_status": "processing", "order_purchase_timestamp": "not-a-timestamp",
            },
        }
        self.store = FakeTransformStore(counts={
            **{spec.table_name: 0 for spec in CSV_SPECS},
            "olist_orders_dataset": 3,
        }, updates=updates)
        result = self._runner(batch_size=3).run(73)
        orders_file = next(file for file in result.files if file.table_name == "olist_orders_dataset")
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(orders_file.status, "succeeded")
        self.assertEqual((orders_file.processed_count, orders_file.valid_count,
                          orders_file.warning_count, orders_file.invalid_count), (3, 1, 1, 1))
        orders_raw = next(file for file in self.store.snapshot.files if file.table_name == "olist_orders_dataset")
        rows = self.store.get_batch_rows(result.transform_run_id, orders_raw.source_file_id)
        self.assertEqual(rows[0].batch_status, "committed")
        staged = [self.store.staged[(orders_raw.table_name, orders_raw.source_file_id, n)] for n in (1, 2, 3)]
        self.assertEqual([record.validation_status for record in staged], ["warning", "invalid", "valid"])
        self.assertIsNone(staged[0].values["order_approved_at"])
        self.assertEqual(staged[0].validation_errors[0].code, "unexpected_missing_delivered_timestamp")
        self.assertIsNone(staged[1].values["order_purchase_timestamp"])

    def test_pending_policy_is_audited_and_other_single_row_batches_are_kept(self):
        updates = {
            ("olist_orders_dataset", 2): {
                "order_status": "future_status", "order_approved_at": "",
            },
        }
        self.store = FakeTransformStore(counts={
            **{spec.table_name: 0 for spec in CSV_SPECS},
            "olist_orders_dataset": 3,
        }, updates=updates)
        result = self._runner(batch_size=3).run(73)
        orders_file = next(file for file in result.files if file.table_name == "olist_orders_dataset")
        raw_file = next(file for file in self.store.snapshot.files if file.table_name == "olist_orders_dataset")
        self.assertEqual(result.status, "partial")
        self.assertEqual((orders_file.processed_count, orders_file.valid_count), (2, 2))
        self.assertEqual(
            {row_number for table, source_id, row_number in self.store.staged
             if table == raw_file.table_name and source_id == raw_file.source_file_id},
            {1, 3},
        )
        checkpoints = self.store.get_batch_rows(result.transform_run_id, raw_file.source_file_id)
        self.assertEqual([batch.batch_status for batch in checkpoints], ["committed", "failed", "committed"])
        self.assertEqual(
            (checkpoints[1].source_row_start, checkpoints[1].source_row_end,
             checkpoints[1].processed_count, checkpoints[1].failure_class,
             checkpoints[1].error_code),
            (2, 2, 0, "configuration", "pending_unknown_order_status_missing_timestamp"),
        )
        self.assertEqual(orders_file.processed_count + 1, orders_file.expected_count)

        staged_before = set(self.store.staged)
        ranges_before = [
            (batch.batch_number, batch.source_row_start, batch.source_row_end,
             batch.batch_status, batch.error_code)
            for batch in checkpoints
        ]
        repeated = self._runner(batch_size=3).run(73)
        checkpoints_after = self.store.get_batch_rows(repeated.transform_run_id, raw_file.source_file_id)
        self.assertEqual(repeated.status, "partial")
        self.assertEqual(set(self.store.staged), staged_before)
        self.assertEqual(
            [(batch.batch_number, batch.source_row_start, batch.source_row_end,
              batch.batch_status, batch.error_code) for batch in checkpoints_after],
            ranges_before,
        )

    def test_unexpected_transformer_exception_rolls_back_batch_and_resumes(self):
        failed = {"once": False}

        calls = {("olist_customers_dataset", 2): 0}

        def transformer(table_name, raw_values, source_file_id, source_row_number):
            key = (table_name, source_row_number)
            calls[key] = calls.get(key, 0) + 1
            if (table_name == "olist_customers_dataset" and source_row_number == 2
                    and calls[key] == 2 and not failed["once"]):
                failed["once"] = True
                raise RuntimeError("synthetic unexpected transformer failure")
            from src.transformation import transform_record
            return transform_record(table_name, raw_values, source_file_id, source_row_number)

        first = RawToStagingOrchestrator(self.store, root=self.root, batch_size=2,
                                         transformer=transformer).run(73)
        customer_file = self.store.snapshot.files[0]
        self.assertEqual(first.status, "failed")
        self.assertEqual(self.store.stage_status_counts(customer_file), {})
        checkpoint = self.store.get_batch_rows(first.transform_run_id, customer_file.source_file_id)[0]
        self.assertEqual((checkpoint.batch_status, checkpoint.failure_class, checkpoint.error_code),
                         ("failed", "technical", "batch_processing_error"))
        resumed = self._runner(batch_size=2).run(73)
        self.assertEqual(resumed.status, "succeeded")
        self.assertEqual(len(self.store.staged), self.store.snapshot.source_record_count)

    def test_raw_count_mismatch_stops_before_creating_run_or_staging(self):
        file = self.store.snapshot.files[0]
        self.store.raw_rows[file.source_file_id].pop()
        with self.assertRaises(SourceSnapshotError):
            self._runner().run(73)
        self.assertEqual(self.store.runs, {})
        self.assertEqual(self.store.staged, {})

    def test_corrupt_committed_counts_are_rejected_on_resume(self):
        first = self._runner().run(73)
        file = self.store.snapshot.files[0]
        key = (first.transform_run_id, file.source_file_id, 1)
        self.store.batches[key] = replace(self.store.batches[key], valid_count=0)
        with self.assertRaises(CheckpointConsistencyError):
            self._runner().run(73)

    def test_succeeded_file_status_counts_must_match_committed_batches(self):
        first = self._runner().run(73)
        file = self.store.snapshot.files[0]
        key = (first.transform_run_id, file.source_file_id)
        self.store.files[key] = replace(self.store.files[key], valid_count=1)
        with self.assertRaises(CheckpointConsistencyError):
            self._runner().run(73)


if __name__ == "__main__":
    unittest.main()
