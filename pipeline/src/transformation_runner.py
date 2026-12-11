"""Orchestrate RAW-to-STAGING batches with transactional checkpoints.

The runner accepts an already-open PostgreSQL connection but never creates
one. Callers must explicitly decide when to invoke it. Unit tests use the
TransformStore protocol and do not connect to PostgreSQL.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Callable, Mapping, Protocol, Sequence

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from src.ingestion.manifest import CSV_SPECS, SPEC_BY_FILE, TableSpec
from src.transformation import (
    StagingRecord,
    UnresolvedTransformationPolicy,
    transform_record,
)


CONTRACT_VERSION = "017-b+018+025"
CONTRACT_PATHS = (
    Path("docs/data-quality/mission-017-staging-data-contract.md"),
    Path("docs/data-quality/mission-018-transform-design.md"),
)
DEFAULT_BATCH_SIZE = 5_000
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_RUN_LOCK_NAMESPACE = "olist-raw-to-staging"


class TransformationRunError(RuntimeError):
    """Base class for safe stop conditions in a transformation run."""


class SourceSnapshotError(TransformationRunError):
    """RAW import audit, manifest, checksum, or counts are inconsistent."""


class CheckpointConsistencyError(TransformationRunError):
    """Persisted ranges or STAGING rows disagree with their checkpoints."""


class VersionConflictError(TransformationRunError):
    """A different code/contract version would mix with occupied STAGING."""


class AttemptLimitError(TransformationRunError):
    """A persisted attempt counter has reached the migration's safety limit."""


class CommitOutcomeUnknown(TransformationRunError):
    """The client lost certainty while PostgreSQL was committing a batch."""


class InfrastructureFailure(TransformationRunError):
    """A database connection/availability error prevented safe continuation."""


class RawRangeError(TransformationRunError):
    """RAW rows do not exactly cover the requested logical source range."""


class BatchPlanMismatchError(CheckpointConsistencyError):
    """A planned range produced a different policy classification at execution."""


@dataclass(frozen=True)
class RawFile:
    file_name: str
    table_name: str
    source_file_id: int
    sha256: str
    record_count: int


@dataclass(frozen=True)
class RawSnapshot:
    raw_import_run_id: int
    archive_sha256: str
    expected_file_count: int
    source_record_count: int
    files: tuple[RawFile, ...]


@dataclass(frozen=True)
class RunState:
    transform_run_id: int
    raw_import_run_id: int
    archive_sha256: str
    contract_sha256: str
    code_fingerprint: str
    run_status: str
    attempt_count: int
    expected_file_count: int
    source_record_count: int
    processed_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    failure_class: str | None
    error_code: str | None


@dataclass(frozen=True)
class FileState:
    transform_run_id: int
    source_file_id: int
    file_name: str
    sha256: str
    table_name: str
    file_status: str
    attempt_count: int
    expected_count: int
    processed_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    failure_class: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class BatchPlan:
    batch_number: int
    source_row_start: int
    source_row_end: int
    expected_count: int


@dataclass(frozen=True)
class BatchState(BatchPlan):
    processed_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    batch_status: str
    attempt_count: int
    failure_class: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class FileResult:
    file_name: str
    table_name: str
    status: str
    expected_count: int
    processed_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    failed_batches: int


@dataclass(frozen=True)
class RunResult:
    transform_run_id: int
    raw_import_run_id: int
    status: str
    already_succeeded: bool
    expected_count: int
    processed_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    files: tuple[FileResult, ...]


class TransformStore(Protocol):
    """Storage operations required by the orchestrator."""

    def transaction(self) -> AbstractContextManager[object]: ...
    def acquire_run_lock(self, raw_import_run_id: int) -> None: ...
    def release_run_lock(self, raw_import_run_id: int) -> None: ...
    def load_raw_snapshot(self, raw_import_run_id: int) -> RawSnapshot: ...
    def list_runs(self, raw_import_run_id: int) -> list[RunState]: ...
    def create_run(self, snapshot: RawSnapshot, contract_sha256: str, code_fingerprint: str) -> int: ...
    def start_existing_run(self, transform_run_id: int) -> None: ...
    def ensure_file_rows(self, transform_run_id: int, snapshot: RawSnapshot) -> None: ...
    def get_file_rows(self, transform_run_id: int) -> list[FileState]: ...
    def ensure_batch_rows(self, transform_run_id: int, file: RawFile, plans: Sequence[BatchPlan]) -> None: ...
    def replace_batch_rows(self, transform_run_id: int, file: RawFile, plans: Sequence[BatchPlan]) -> None: ...
    def get_batch_rows(self, transform_run_id: int, source_file_id: int) -> list[BatchState]: ...
    def stage_status_counts(self, file: RawFile, row_start: int | None = None, row_end: int | None = None) -> dict[str, int]: ...
    def raw_batch(self, file: RawFile, row_start: int, row_end: int) -> list[tuple[object, ...]]: ...
    def start_file(self, transform_run_id: int, file: RawFile) -> None: ...
    def start_batch(self, transform_run_id: int, source_file_id: int, batch_number: int) -> None: ...
    def insert_staging_records(self, records: Sequence[StagingRecord]) -> None: ...
    def commit_batch(self, transform_run_id: int, source_file_id: int, batch_number: int,
                     processed: int, valid: int, warning: int, invalid: int) -> None: ...
    def fail_batch(self, transform_run_id: int, source_file_id: int, batch_number: int,
                   failure_class: str, error_code: str) -> None: ...
    def finish_file(self, transform_run_id: int, file: RawFile, status: str,
                    counts: Mapping[str, int], failure_class: str | None,
                    error_code: str | None) -> None: ...
    def finish_run(self, transform_run_id: int, status: str, counts: Mapping[str, int],
                   failure_class: str | None, error_code: str | None) -> None: ...


def fingerprint_files(root: Path, paths: Sequence[Path]) -> str:
    """Hash paths and exact working-tree bytes, independent of Git state."""
    root = root.resolve()
    digest = hashlib.sha256()
    for relative in sorted((Path(item) for item in paths), key=lambda item: item.as_posix()):
        path = root / relative
        if not path.is_file():
            raise TransformationRunError("Arquivo necessário ao fingerprint não existe.")
        data = path.read_bytes()
        name = relative.as_posix().encode("utf-8")
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def compute_contract_checksum(root: Path) -> str:
    """Hash the approved data contract and transformation design documents."""
    return fingerprint_files(root, CONTRACT_PATHS)


def compute_code_fingerprint(root: Path) -> str:
    """Hash every Python source under src, including uncommitted local edits."""
    source_root = root / "src"
    if not source_root.is_dir():
        raise TransformationRunError("Diretório de código-fonte não existe.")
    paths = [path.relative_to(root) for path in source_root.rglob("*.py")]
    if not paths:
        raise TransformationRunError("Nenhum arquivo Python encontrado para fingerprint.")
    return fingerprint_files(root, paths)


def make_batch_plan(record_count: int, batch_size: int) -> tuple[BatchPlan, ...]:
    if record_count < 0:
        raise ValueError("record_count não pode ser negativo.")
    if batch_size <= 0:
        raise ValueError("batch_size precisa ser positivo.")
    return tuple(
        BatchPlan(
            batch_number=index,
            source_row_start=start,
            source_row_end=min(start + batch_size - 1, record_count),
            expected_count=min(batch_size, record_count - start + 1),
        )
        for index, start in enumerate(range(1, record_count + 1, batch_size), start=1)
    )


def validate_batch_ranges(ranges: Sequence[BatchPlan], expected_count: int) -> None:
    """Require unique, ordered, contiguous, complete 1-based row coverage."""
    ordered = sorted(ranges, key=lambda item: item.source_row_start)
    if expected_count == 0:
        if ordered:
            raise CheckpointConsistencyError("Arquivo vazio possui faixas de lote.")
        return
    if not ordered:
        raise CheckpointConsistencyError("Checkpoint não cobre a origem.")
    if [item.batch_number for item in sorted(ordered, key=lambda item: item.batch_number)] != list(
        range(1, len(ordered) + 1)
    ):
        raise CheckpointConsistencyError("Numeração de lotes possui duplicidade ou lacuna.")
    next_row = 1
    for item in ordered:
        if item.source_row_start < next_row:
            raise CheckpointConsistencyError("Faixas de checkpoint se sobrepõem.")
        if item.source_row_start > next_row:
            raise CheckpointConsistencyError("Faixas de checkpoint possuem lacuna.")
        if item.source_row_end < item.source_row_start:
            raise CheckpointConsistencyError("Faixa de checkpoint tem limites invertidos.")
        if item.expected_count != item.source_row_end - item.source_row_start + 1:
            raise CheckpointConsistencyError("Contagem esperada não corresponde ao intervalo.")
        next_row = item.source_row_end + 1
    if next_row != expected_count + 1:
        raise CheckpointConsistencyError("Cobertura de checkpoints não termina na última linha.")


def make_divisible_batch_plan(
    record_count: int, batch_size: int, pending_rows: Sequence[int]
) -> tuple[BatchPlan, ...]:
    """Split pending source rows into singleton checkpoints and chunk neighbors."""
    if record_count < 0:
        raise ValueError("record_count não pode ser negativo.")
    if batch_size <= 0:
        raise ValueError("batch_size precisa ser positivo.")
    pending = tuple(pending_rows)
    if pending != tuple(sorted(set(pending))):
        raise CheckpointConsistencyError("Linhas pendentes devem ser únicas e ordenadas.")
    if any(row_number < 1 or row_number > record_count for row_number in pending):
        raise CheckpointConsistencyError("Linha pendente está fora da origem RAW.")

    plans: list[BatchPlan] = []

    def append_processable(start: int, end: int) -> None:
        while start <= end:
            chunk_end = min(start + batch_size - 1, end)
            plans.append(BatchPlan(len(plans) + 1, start, chunk_end, chunk_end - start + 1))
            start = chunk_end + 1

    next_row = 1
    for pending_row in pending:
        append_processable(next_row, pending_row - 1)
        plans.append(BatchPlan(len(plans) + 1, pending_row, pending_row, 1))
        next_row = pending_row + 1
    append_processable(next_row, record_count)

    result = tuple(plans)
    validate_divisible_batch_plan(result, record_count, batch_size, pending)
    return result


def validate_divisible_batch_plan(
    plans: Sequence[BatchPlan], record_count: int, batch_size: int,
    pending_rows: Sequence[int],
) -> None:
    """Validate complete coverage, size limits, and singleton pending ranges."""
    validate_batch_ranges(plans, record_count)
    pending = set(pending_rows)
    represented_pending: set[int] = set()
    for plan in plans:
        contained = pending.intersection(range(plan.source_row_start, plan.source_row_end + 1))
        if contained:
            if plan.source_row_start != plan.source_row_end or len(contained) != 1:
                raise CheckpointConsistencyError("Política pendente não está isolada em faixa individual.")
            represented_pending.update(contained)
        elif plan.expected_count > batch_size:
            raise CheckpointConsistencyError("Faixa processável excede batch_size.")
    if represented_pending != pending:
        raise CheckpointConsistencyError("Plano não representa todas as linhas pendentes.")


_PENDING_POLICY_ERROR_CODES = {
    "scientific_notation_grammar": "pending_scientific_notation_grammar",
    "unknown_order_status_missing_timestamp": "pending_unknown_order_status_missing_timestamp",
}


def pending_policy_error_code(policy: str) -> str:
    """Return a stable schema-safe code without source values."""
    return _PENDING_POLICY_ERROR_CODES.get(policy, "pending_transformation_policy")


def _count_tuple() -> dict[str, int]:
    return {"processed": 0, "valid": 0, "warning": 0, "invalid": 0}


def _counts_from_records(records: Sequence[StagingRecord]) -> dict[str, int]:
    counts = _count_tuple()
    counts["processed"] = len(records)
    for record in records:
        if record.validation_status not in {"valid", "warning", "invalid"}:
            raise CheckpointConsistencyError("Transformador retornou status não persistível.")
        counts[record.validation_status] += 1
    if counts["processed"] != counts["valid"] + counts["warning"] + counts["invalid"]:
        raise CheckpointConsistencyError("Contagens de status não reconciliam.")
    return counts


def _check_counts_match(expected: Mapping[str, int], actual: Mapping[str, int]) -> bool:
    return all(expected.get(key, 0) == actual.get(key, 0) for key in ("processed", "valid", "warning", "invalid"))


class PostgresTransformStore:
    """SQL adapter. It performs only the operations called by this runner."""

    def __init__(self, connection: psycopg.Connection) -> None:
        self.connection = connection

    def transaction(self):
        return self.connection.transaction()

    @staticmethod
    def _lock_key(raw_import_run_id: int) -> int:
        raw = f"{_RUN_LOCK_NAMESPACE}:{raw_import_run_id}".encode("ascii")
        return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big", signed=True)

    def acquire_run_lock(self, raw_import_run_id: int) -> None:
        self.connection.execute("SELECT pg_advisory_lock(%s)", (self._lock_key(raw_import_run_id),))

    def release_run_lock(self, raw_import_run_id: int) -> None:
        self.connection.execute("SELECT pg_advisory_unlock(%s)", (self._lock_key(raw_import_run_id),))

    def load_raw_snapshot(self, raw_import_run_id: int) -> RawSnapshot:
        row = self.connection.execute(
            """SELECT archive_sha256, run_status, expected_file_count, source_record_count
                 FROM raw.import_run WHERE run_id = %s""",
            (raw_import_run_id,),
        ).fetchone()
        if row is None:
            raise SourceSnapshotError("Execução RAW informada não existe.")
        archive_sha, run_status, expected_file_count, source_record_count = row
        archive_sha = str(archive_sha).strip()
        if run_status != "succeeded" or not _SHA256_RE.fullmatch(archive_sha):
            raise SourceSnapshotError("Execução RAW não está concluída ou checksum é inválido.")
        file_rows = self.connection.execute(
            """SELECT source_file_name, source_file_id, source_sha256,
                      source_record_count, run_status
                 FROM raw.import_file_run WHERE run_id = %s""",
            (raw_import_run_id,),
        ).fetchall()
        by_name = {str(item[0]): item for item in file_rows}
        expected_names = {spec.file_name for spec in CSV_SPECS}
        if len(file_rows) != len(CSV_SPECS) or set(by_name) != expected_names:
            raise SourceSnapshotError("Arquivos RAW não correspondem ao manifesto aprovado.")
        files: list[RawFile] = []
        ids: set[int] = set()
        for spec in CSV_SPECS:
            name, source_file_id, file_sha, file_count, status = by_name[spec.file_name]
            if status not in {"loaded", "skipped"} or source_file_id is None or file_sha is None or file_count is None:
                raise SourceSnapshotError("Metadados de uma fonte RAW estão incompletos.")
            source_file_id = int(source_file_id)
            file_sha = str(file_sha).strip()
            file_count = int(file_count)
            if source_file_id <= 0 or source_file_id in ids or not _SHA256_RE.fullmatch(file_sha) or file_count < 0:
                raise SourceSnapshotError("Identidade/checksum/contagem de uma fonte RAW é inválida.")
            ids.add(source_file_id)
            actual = self.connection.execute(
                sql.SQL("SELECT count(*) FROM raw.{} WHERE source_file_id = %s").format(
                    sql.Identifier(spec.table_name)
                ),
                (source_file_id,),
            ).fetchone()[0]
            if int(actual) != file_count:
                raise SourceSnapshotError("Contagem RAW difere da auditoria por arquivo.")
            files.append(RawFile(spec.file_name, spec.table_name, source_file_id, file_sha, file_count))
        if int(expected_file_count) != len(CSV_SPECS):
            raise SourceSnapshotError("Quantidade esperada de arquivos RAW difere do manifesto.")
        if sum(item.record_count for item in files) != int(source_record_count):
            raise SourceSnapshotError("Contagem total dos arquivos difere da execução RAW.")
        return RawSnapshot(
            raw_import_run_id,
            archive_sha,
            int(expected_file_count),
            int(source_record_count),
            tuple(files),
        )

    def list_runs(self, raw_import_run_id: int) -> list[RunState]:
        rows = self.connection.execute(
            """SELECT transform_run_id, raw_import_run_id, archive_sha256,
                      contract_sha256, code_fingerprint, run_status, attempt_count,
                      expected_file_count, source_record_count, processed_count,
                      valid_count, warning_count, invalid_count, failure_class, error_code
                 FROM staging.transform_run WHERE raw_import_run_id = %s
                 ORDER BY transform_run_id""",
            (raw_import_run_id,),
        ).fetchall()
        return [RunState(
            int(r[0]), int(r[1]), str(r[2]).strip(), str(r[3]).strip(), str(r[4]),
            str(r[5]), int(r[6]), int(r[7]), int(r[8]), int(r[9]), int(r[10]),
            int(r[11]), int(r[12]), r[13], r[14],
        ) for r in rows]

    def create_run(self, snapshot: RawSnapshot, contract_sha256: str, code_fingerprint: str) -> int:
        return int(self.connection.execute(
            """INSERT INTO staging.transform_run (
                   raw_import_run_id, archive_sha256, contract_version, contract_sha256,
                   code_fingerprint, run_status, attempt_count, expected_file_count,
                   source_record_count
               ) VALUES (%s,%s,%s,%s,%s,'running',1,%s,%s)
               RETURNING transform_run_id""",
            (snapshot.raw_import_run_id, snapshot.archive_sha256, CONTRACT_VERSION,
             contract_sha256, code_fingerprint, snapshot.expected_file_count,
             snapshot.source_record_count),
        ).fetchone()[0])

    def start_existing_run(self, transform_run_id: int) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_run
                  SET run_status='running', attempt_count=attempt_count+1,
                      last_attempt_at=CURRENT_TIMESTAMP, finished_at=NULL,
                      failure_class=NULL, error_code=NULL
                WHERE transform_run_id=%s AND run_status IN ('running','partial','failed')
                  AND attempt_count < 1000""",
            (transform_run_id,),
        )
        if cursor.rowcount != 1:
            raise AttemptLimitError("Execução atingiu limite de tentativas ou estado incompatível.")

    def ensure_file_rows(self, transform_run_id: int, snapshot: RawSnapshot) -> None:
        for file in snapshot.files:
            self.connection.execute(
                """INSERT INTO staging.transform_file_run (
                       transform_run_id, raw_import_run_id, source_file_id,
                       source_file_name, source_sha256, target_table, file_status,
                       attempt_count, expected_count
                   ) VALUES (%s,%s,%s,%s,%s,%s,'pending',0,%s)
                   ON CONFLICT (transform_run_id, source_file_id) DO NOTHING""",
                (transform_run_id, snapshot.raw_import_run_id, file.source_file_id,
                 file.file_name, file.sha256, file.table_name, file.record_count),
            )

    def get_file_rows(self, transform_run_id: int) -> list[FileState]:
        rows = self.connection.execute(
            """SELECT transform_run_id, source_file_id, source_file_name, source_sha256,
                      target_table, file_status, attempt_count, expected_count,
                      processed_count, valid_count, warning_count, invalid_count,
                      failure_class, error_code
                 FROM staging.transform_file_run WHERE transform_run_id=%s
                 ORDER BY source_file_id""",
            (transform_run_id,),
        ).fetchall()
        return [FileState(
            int(r[0]), int(r[1]), str(r[2]), str(r[3]).strip(), str(r[4]), str(r[5]),
            int(r[6]), int(r[7]), int(r[8]), int(r[9]), int(r[10]), int(r[11]), r[12], r[13],
        ) for r in rows]

    def ensure_batch_rows(self, transform_run_id: int, file: RawFile, plans: Sequence[BatchPlan]) -> None:
        if not plans:
            return
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO staging.transform_batch (
                       transform_run_id, source_file_id, batch_number, source_row_start,
                       source_row_end, expected_count, batch_status, attempt_count
                   ) VALUES (%s,%s,%s,%s,%s,%s,'pending',0)
                   ON CONFLICT (transform_run_id, source_file_id, batch_number) DO NOTHING""",
                [
                    (transform_run_id, file.source_file_id, p.batch_number,
                     p.source_row_start, p.source_row_end, p.expected_count)
                    for p in plans
                ],
            )

    def replace_batch_rows(self, transform_run_id: int, file: RawFile, plans: Sequence[BatchPlan]) -> None:
        existing = self.get_batch_rows(transform_run_id, file.source_file_id)
        if any(
            batch.batch_status in {"committed", "running"}
            or batch.processed_count != 0
            or batch.valid_count != 0
            or batch.warning_count != 0
            or batch.invalid_count != 0
            for batch in existing
        ):
            raise CheckpointConsistencyError("Não é seguro substituir checkpoints confirmados ou ativos.")
        if sum(self.stage_status_counts(file).values()):
            raise CheckpointConsistencyError("Não é seguro substituir checkpoints com linhas STAGING.")
        self.connection.execute(
            "DELETE FROM staging.transform_batch WHERE transform_run_id=%s AND source_file_id=%s",
            (transform_run_id, file.source_file_id),
        )
        self.ensure_batch_rows(transform_run_id, file, plans)

    def get_batch_rows(self, transform_run_id: int, source_file_id: int) -> list[BatchState]:
        rows = self.connection.execute(
            """SELECT batch_number, source_row_start, source_row_end, expected_count,
                      processed_count, valid_count, warning_count, invalid_count,
                      batch_status, attempt_count, failure_class, error_code
                 FROM staging.transform_batch
                WHERE transform_run_id=%s AND source_file_id=%s ORDER BY batch_number""",
            (transform_run_id, source_file_id),
        ).fetchall()
        return [BatchState(
            int(r[0]), int(r[1]), int(r[2]), int(r[3]), int(r[4]), int(r[5]),
            int(r[6]), int(r[7]), str(r[8]), int(r[9]), r[10], r[11],
        ) for r in rows]

    def stage_status_counts(self, file: RawFile, row_start: int | None = None,
                            row_end: int | None = None) -> dict[str, int]:
        table = sql.Identifier("staging", file.table_name)
        if row_start is None:
            query = sql.SQL(
                "SELECT validation_status,count(*) FROM {} WHERE source_file_id=%s GROUP BY validation_status"
            ).format(table)
            params = (file.source_file_id,)
        else:
            query = sql.SQL(
                "SELECT validation_status,count(*) FROM {} WHERE source_file_id=%s "
                "AND source_row_number BETWEEN %s AND %s GROUP BY validation_status"
            ).format(table)
            params = (file.source_file_id, row_start, row_end)
        return {str(status): int(count) for status, count in self.connection.execute(query, params).fetchall()}

    def raw_batch(self, file: RawFile, row_start: int, row_end: int) -> list[tuple[object, ...]]:
        spec = SPEC_BY_FILE.get(file.file_name)
        if spec is None or spec.table_name != file.table_name:
            raise SourceSnapshotError("Mapeamento de fonte diverge do manifesto.")
        columns = sql.SQL(",").join(sql.Identifier(column) for column in spec.columns)
        query = sql.SQL(
            "SELECT source_file_id,source_row_number,{} FROM raw.{} "
            "WHERE source_file_id=%s AND source_row_number BETWEEN %s AND %s "
            "ORDER BY source_row_number"
        ).format(columns, sql.Identifier(file.table_name))
        return self.connection.execute(query, (file.source_file_id, row_start, row_end)).fetchall()

    def start_file(self, transform_run_id: int, file: RawFile) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_file_run
                  SET file_status='running', attempt_count=attempt_count+1,
                      started_at=COALESCE(started_at,CURRENT_TIMESTAMP), finished_at=NULL,
                      failure_class=NULL,error_code=NULL
                WHERE transform_run_id=%s AND source_file_id=%s
                  AND file_status IN ('pending','running','partial','failed')
                  AND attempt_count < 1000""",
            (transform_run_id, file.source_file_id),
        )
        if cursor.rowcount != 1:
            raise AttemptLimitError("Arquivo atingiu limite de tentativas ou estado incompatível.")

    def start_batch(self, transform_run_id: int, source_file_id: int, batch_number: int) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_batch
                  SET batch_status='running',attempt_count=attempt_count+1,
                      started_at=COALESCE(started_at,CURRENT_TIMESTAMP),finished_at=NULL,
                      failure_class=NULL,error_code=NULL
                WHERE transform_run_id=%s AND source_file_id=%s AND batch_number=%s
                  AND batch_status IN ('pending','failed') AND attempt_count < 1000""",
            (transform_run_id, source_file_id, batch_number),
        )
        if cursor.rowcount != 1:
            raise AttemptLimitError("Lote não está disponível ou atingiu limite de tentativas.")

    def insert_staging_records(self, records: Sequence[StagingRecord]) -> None:
        if not records:
            return
        table_name = records[0].table_name
        if table_name not in {spec.table_name for spec in CSV_SPECS}:
            raise SourceSnapshotError("Tabela STAGING não está no manifesto aprovado.")
        spec = next(item for item in CSV_SPECS if item.table_name == table_name)
        columns = (
            "source_file_id", "source_row_number", "validation_status",
            "validation_errors", "validated_at", *spec.columns,
        )
        statement = sql.SQL("INSERT INTO staging.{} ({}) VALUES ({})").format(
            sql.Identifier(table_name),
            sql.SQL(",").join(sql.Identifier(column) for column in columns),
            sql.SQL(",").join(sql.Placeholder() for _ in columns),
        )
        parameters = []
        for record in records:
            if record.table_name != table_name:
                raise CheckpointConsistencyError("Um lote contém mais de uma tabela STAGING.")
            row = record.as_staging_row()
            parameters.append((
                row["source_file_id"], row["source_row_number"], row["validation_status"],
                Jsonb(row["validation_errors"]), row["validated_at"],
                *(row[column] for column in spec.columns),
            ))
        with self.connection.cursor() as cursor:
            cursor.executemany(statement, parameters)

    def commit_batch(self, transform_run_id: int, source_file_id: int, batch_number: int,
                     processed: int, valid: int, warning: int, invalid: int) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_batch
                  SET batch_status='committed',processed_count=%s,valid_count=%s,
                      warning_count=%s,invalid_count=%s,finished_at=CURRENT_TIMESTAMP,
                      failure_class=NULL,error_code=NULL
                WHERE transform_run_id=%s AND source_file_id=%s AND batch_number=%s
                  AND batch_status='running'""",
            (processed, valid, warning, invalid, transform_run_id, source_file_id, batch_number),
        )
        if cursor.rowcount != 1:
            raise CheckpointConsistencyError("Checkpoint não pôde ser confirmado.")

    def fail_batch(self, transform_run_id: int, source_file_id: int, batch_number: int,
                   failure_class: str, error_code: str) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_batch
                  SET batch_status='failed',attempt_count=attempt_count+1,
                      started_at=COALESCE(started_at,CURRENT_TIMESTAMP),finished_at=CURRENT_TIMESTAMP,
                      failure_class=%s,error_code=%s
                WHERE transform_run_id=%s AND source_file_id=%s AND batch_number=%s
                  AND batch_status IN ('pending','failed') AND attempt_count < 1000""",
            (failure_class, error_code, transform_run_id, source_file_id, batch_number),
        )
        if cursor.rowcount != 1:
            raise AttemptLimitError("Falha do lote não pôde ser registrada com segurança.")

    def finish_file(self, transform_run_id: int, file: RawFile, status: str,
                    counts: Mapping[str, int], failure_class: str | None,
                    error_code: str | None) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_file_run
                  SET file_status=%s,processed_count=%s,valid_count=%s,warning_count=%s,
                      invalid_count=%s,finished_at=CURRENT_TIMESTAMP,
                      failure_class=%s,error_code=%s
                WHERE transform_run_id=%s AND source_file_id=%s""",
            (status, counts["processed"], counts["valid"], counts["warning"],
             counts["invalid"], failure_class, error_code, transform_run_id,
             file.source_file_id),
        )
        if cursor.rowcount != 1:
            raise CheckpointConsistencyError("Registro de auditoria do arquivo desapareceu.")

    def finish_run(self, transform_run_id: int, status: str, counts: Mapping[str, int],
                   failure_class: str | None, error_code: str | None) -> None:
        cursor = self.connection.execute(
            """UPDATE staging.transform_run
                  SET run_status=%s,processed_count=%s,valid_count=%s,warning_count=%s,
                      invalid_count=%s,finished_at=CURRENT_TIMESTAMP,
                      failure_class=%s,error_code=%s
                WHERE transform_run_id=%s AND run_status='running'""",
            (status, counts["processed"], counts["valid"], counts["warning"],
             counts["invalid"], failure_class, error_code, transform_run_id),
        )
        if cursor.rowcount != 1:
            raise CheckpointConsistencyError("Execução de transformação não pôde ser finalizada.")


def _validate_file_rows(states: Sequence[FileState], snapshot: RawSnapshot,
                        transform_run_id: int) -> dict[int, FileState]:
    by_id = {state.source_file_id: state for state in states}
    if len(states) != len(snapshot.files) or len(by_id) != len(states):
        raise CheckpointConsistencyError("Quantidade/identidade dos arquivos auditados diverge.")
    for file in snapshot.files:
        state = by_id.get(file.source_file_id)
        if state is None or (
            state.transform_run_id != transform_run_id
            or state.file_name != file.file_name
            or state.sha256 != file.sha256
            or state.table_name != file.table_name
            or state.expected_count != file.record_count
        ):
            raise CheckpointConsistencyError("Metadados do arquivo transformado divergem da origem RAW.")
    return by_id


def _validate_checkpoint_rows(
    store: TransformStore,
    transform_run_id: int,
    file: RawFile,
    file_state: FileState,
    plans: Sequence[BatchPlan],
    batches: Sequence[BatchState],
) -> tuple[BatchState, ...]:
    validate_batch_ranges(batches, file.record_count)
    planned = [(p.batch_number, p.source_row_start, p.source_row_end, p.expected_count) for p in plans]
    persisted = [(b.batch_number, b.source_row_start, b.source_row_end, b.expected_count) for b in batches]
    if planned != persisted:
        raise CheckpointConsistencyError("Plano de lotes mudou desde a criação dos checkpoints.")

    committed_expected = _count_tuple()
    committed_states: list[BatchState] = []
    for batch in batches:
        if batch.batch_status == "running":
            raise CheckpointConsistencyError("Lote persistido como running viola a atomicidade aprovada.")
        if batch.batch_status == "committed":
            expected_counts = {
                "processed": batch.processed_count,
                "valid": batch.valid_count,
                "warning": batch.warning_count,
                "invalid": batch.invalid_count,
            }
            if (batch.processed_count != batch.expected_count
                    or batch.processed_count != batch.valid_count + batch.warning_count + batch.invalid_count):
                raise CheckpointConsistencyError("Contagens do lote committed são inconsistentes.")
            actual_status = store.stage_status_counts(
                file, batch.source_row_start, batch.source_row_end
            )
            actual = {
                "processed": sum(actual_status.values()),
                "valid": actual_status.get("valid", 0),
                "warning": actual_status.get("warning", 0),
                "invalid": actual_status.get("invalid", 0),
            }
            if actual_status.keys() - {"valid", "warning", "invalid"} or not _check_counts_match(expected_counts, actual):
                raise CheckpointConsistencyError("Linhas STAGING não reconciliam com lote committed.")
            for key in committed_expected:
                committed_expected[key] += expected_counts[key]
            committed_states.append(batch)
        elif batch.batch_status in {"pending", "failed"}:
            actual_status = store.stage_status_counts(
                file, batch.source_row_start, batch.source_row_end
            )
            if sum(actual_status.values()) != 0:
                raise CheckpointConsistencyError("Há linhas STAGING sem checkpoint committed.")
        else:
            raise CheckpointConsistencyError("Estado de checkpoint desconhecido.")

    actual_file_status = store.stage_status_counts(file)
    actual_file_counts = {
        "processed": sum(actual_file_status.values()),
        "valid": actual_file_status.get("valid", 0),
        "warning": actual_file_status.get("warning", 0),
        "invalid": actual_file_status.get("invalid", 0),
    }
    if actual_file_status.keys() - {"valid", "warning", "invalid"}:
        raise CheckpointConsistencyError("STAGING contém status fora do contrato.")
    if not _check_counts_match(committed_expected, actual_file_counts):
        raise CheckpointConsistencyError("Contagem STAGING por arquivo diverge dos lotes confirmados.")
    file_audit_counts = {
        "processed": file_state.processed_count,
        "valid": file_state.valid_count,
        "warning": file_state.warning_count,
        "invalid": file_state.invalid_count,
    }
    if any(file_audit_counts[key] > committed_expected[key] for key in committed_expected):
        raise CheckpointConsistencyError("Auditoria do arquivo excede as linhas checkpointed.")
    if file_state.file_status == "succeeded" and not _check_counts_match(
        file_audit_counts, committed_expected
    ):
        raise CheckpointConsistencyError("Auditoria succeeded diverge das contagens dos checkpoints.")
    if file_state.processed_count != committed_expected["processed"]:
        # A execução pode ter caído depois do commit do último lote e antes de
        # atualizar a linha de auditoria do arquivo; reconciliar esse estado.
        if file_state.file_status == "succeeded":
            raise CheckpointConsistencyError("Arquivo succeeded diverge dos checkpoints committed.")
    return tuple(batches)


def persist_checkpoint_plan(
    store: TransformStore,
    transform_run_id: int,
    file: RawFile,
    plans: Sequence[BatchPlan],
) -> None:
    """Persist an exact plan or safely replace only uncommitted empty ranges."""
    existing = store.get_batch_rows(transform_run_id, file.source_file_id)
    expected = [
        (p.batch_number, p.source_row_start, p.source_row_end, p.expected_count)
        for p in plans
    ]
    actual = [
        (b.batch_number, b.source_row_start, b.source_row_end, b.expected_count)
        for b in existing
    ]
    if not existing:
        store.ensure_batch_rows(transform_run_id, file, plans)
    elif actual != expected:
        store.replace_batch_rows(transform_run_id, file, plans)


def _make_file_result(file: RawFile, status: str, counts: Mapping[str, int], failed_batches: int) -> FileResult:
    return FileResult(file.file_name, file.table_name, status, file.record_count,
                      counts["processed"], counts["valid"], counts["warning"],
                      counts["invalid"], failed_batches)


def discover_divisible_batch_plan(
    store: TransformStore,
    file: RawFile,
    batch_size: int,
    transformer: Callable[..., StagingRecord],
) -> tuple[tuple[BatchPlan, ...], dict[int, str]]:
    """Stream RAW in bounded windows and retain only unresolved row policies."""
    pending: dict[int, str] = {}
    for window in make_batch_plan(file.record_count, batch_size):
        raw_rows = store.raw_batch(file, window.source_row_start, window.source_row_end)
        _validate_raw_range(file, window, raw_rows)
        for row in raw_rows:
            source_file_id = int(row[0])
            source_row_number = int(row[1])
            values = dict(zip(SPEC_BY_FILE[file.file_name].columns, row[2:], strict=True))
            try:
                record = transformer(file.table_name, values, source_file_id, source_row_number)
            except UnresolvedTransformationPolicy as exc:
                if source_row_number in pending:
                    raise RawRangeError("Linha RAW repetida durante o planejamento.")
                pending[source_row_number] = exc.policy
                continue
            if (not isinstance(record, StagingRecord)
                    or record.table_name != file.table_name
                    or record.source_file_id != file.source_file_id
                    or record.source_row_number != source_row_number):
                raise CheckpointConsistencyError("Transformador retornou resultado incompatível com a origem.")
            _counts_from_records((record,))
    plans = make_divisible_batch_plan(
        file.record_count, batch_size, tuple(sorted(pending))
    )
    return plans, pending


class RawToStagingOrchestrator:
    def __init__(
        self,
        store: TransformStore,
        *,
        root: Path,
        batch_size: int = DEFAULT_BATCH_SIZE,
        transformer: Callable[..., StagingRecord] = transform_record,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size precisa ser positivo.")
        self.store = store
        self.root = root.resolve()
        self.batch_size = batch_size
        self.transformer = transformer

    def _validate_completed_run(
        self, state: RunState, snapshot: RawSnapshot, contract_sha256: str,
        code_fingerprint: str, files: Sequence[FileState],
        plans_by_file: Mapping[int, Sequence[BatchPlan]],
    ) -> RunResult:
        if state.run_status != "succeeded":
            raise CheckpointConsistencyError("Execução indicada como concluída não está succeeded.")
        if state.contract_sha256 != contract_sha256 or state.code_fingerprint != code_fingerprint:
            raise VersionConflictError("Fingerprint diverge da execução concluída.")
        by_id = _validate_file_rows(files, snapshot, state.transform_run_id)
        file_results: list[FileResult] = []
        aggregate = _count_tuple()
        for file in snapshot.files:
            file_state = by_id[file.source_file_id]
            plans = plans_by_file[file.source_file_id]
            batches = self.store.get_batch_rows(state.transform_run_id, file.source_file_id)
            _validate_checkpoint_rows(
                self.store, state.transform_run_id, file, file_state, plans, batches
            )
            if file_state.file_status != "succeeded" or any(b.batch_status != "committed" for b in batches):
                raise CheckpointConsistencyError("Execução succeeded possui arquivo/lote incompleto.")
            counts = {"processed": file_state.processed_count, "valid": file_state.valid_count,
                      "warning": file_state.warning_count, "invalid": file_state.invalid_count}
            if counts["processed"] != file.record_count or counts["processed"] != counts["valid"] + counts["warning"] + counts["invalid"]:
                raise CheckpointConsistencyError("Contagens do arquivo succeeded não reconciliam.")
            for key in aggregate:
                aggregate[key] += counts[key]
            file_results.append(_make_file_result(file, "succeeded", counts, 0))
        if aggregate["processed"] != snapshot.source_record_count:
            raise CheckpointConsistencyError("Contagem da execução succeeded diverge da origem RAW.")
        if (state.processed_count, state.valid_count, state.warning_count, state.invalid_count) != (
            aggregate["processed"], aggregate["valid"], aggregate["warning"], aggregate["invalid"]
        ):
            raise CheckpointConsistencyError("Agregados da execução succeeded não reconciliam.")
        return RunResult(state.transform_run_id, snapshot.raw_import_run_id, "succeeded", True,
                         snapshot.source_record_count, aggregate["processed"], aggregate["valid"],
                         aggregate["warning"], aggregate["invalid"], tuple(file_results))

    def run(self, raw_import_run_id: int) -> RunResult:
        if raw_import_run_id <= 0:
            raise ValueError("raw_import_run_id deve ser positivo.")
        contract_sha = compute_contract_checksum(self.root)
        code_fingerprint = compute_code_fingerprint(self.root)
        lock_acquired = False
        try:
            with self.store.transaction():
                self.store.acquire_run_lock(raw_import_run_id)
            lock_acquired = True
            with self.store.transaction():
                snapshot = self.store.load_raw_snapshot(raw_import_run_id)
                prior_runs = self.store.list_runs(raw_import_run_id)
                matching = next((run for run in prior_runs
                                 if run.contract_sha256 == contract_sha
                                 and run.code_fingerprint == code_fingerprint), None)
                staged_total = 0
                for file in snapshot.files:
                    staged_total += sum(self.store.stage_status_counts(file).values())
                if matching is None and staged_total:
                    raise VersionConflictError(
                        "Há linhas STAGING para esta origem; contrato/código diferente não pode reutilizá-las."
                    )
                if matching is not None and matching.run_status != "succeeded" and matching.attempt_count >= 1000:
                    raise AttemptLimitError("Execução atingiu o limite de tentativas.")

            plans_by_file: dict[int, tuple[BatchPlan, ...]] = {}
            pending_by_file: dict[int, dict[int, str]] = {}
            for file in snapshot.files:
                plans_by_file[file.source_file_id], pending_by_file[file.source_file_id] = (
                    discover_divisible_batch_plan(
                        self.store, file, self.batch_size, self.transformer
                    )
                )

            with self.store.transaction():
                if matching is None:
                    run_id = self.store.create_run(snapshot, contract_sha, code_fingerprint)
                else:
                    run_id = matching.transform_run_id
                    if matching.run_status != "succeeded":
                        self.store.start_existing_run(run_id)
                self.store.ensure_file_rows(run_id, snapshot)
                file_states = _validate_file_rows(self.store.get_file_rows(run_id), snapshot, run_id)
                for file in snapshot.files:
                    plans = plans_by_file[file.source_file_id]
                    file_state = file_states[file.source_file_id]
                    batches = self.store.get_batch_rows(run_id, file.source_file_id)
                    actual_ranges = [
                        (b.batch_number, b.source_row_start, b.source_row_end, b.expected_count)
                        for b in batches
                    ]
                    expected_ranges = [
                        (p.batch_number, p.source_row_start, p.source_row_end, p.expected_count)
                        for p in plans
                    ]
                    if (actual_ranges != expected_ranges
                            and file_state.file_status == "succeeded"):
                        raise CheckpointConsistencyError(
                            "Arquivo succeeded possui plano de checkpoints divergente."
                        )
                    persist_checkpoint_plan(self.store, run_id, file, plans)

                for file in snapshot.files:
                    file_state = file_states[file.source_file_id]
                    batches = self.store.get_batch_rows(run_id, file.source_file_id)
                    _validate_checkpoint_rows(
                        self.store, run_id, file, file_state,
                        plans_by_file[file.source_file_id], batches,
                    )
                    if file_state.file_status == "succeeded" and any(
                        batch.batch_status != "committed" for batch in batches
                    ):
                        raise CheckpointConsistencyError("Arquivo succeeded contém lote não confirmado.")

                if matching is not None and matching.run_status == "succeeded":
                    existing_files = self.store.get_file_rows(run_id)
                    return self._validate_completed_run(
                        matching, snapshot, contract_sha, code_fingerprint,
                        existing_files, plans_by_file,
                    )

            return self._process_run(
                run_id, snapshot, contract_sha, code_fingerprint,
                plans_by_file, pending_by_file,
            )
        finally:
            if lock_acquired:
                try:
                    with self.store.transaction():
                        self.store.release_run_lock(raw_import_run_id)
                except Exception:
                    # A broken connection releases a PostgreSQL session lock
                    # when the owning session closes; do not mask the original.
                    pass

    def _process_run(self, run_id: int, snapshot: RawSnapshot,
                     contract_sha: str, code_fingerprint: str,
                     plans_by_file: Mapping[int, Sequence[BatchPlan]],
                     pending_by_file: Mapping[int, Mapping[int, str]]) -> RunResult:
        file_results: dict[int, FileResult] = {}
        first_failure_class: str | None = None
        first_error_code: str | None = None
        stop_after_technical_failure = False

        for file in snapshot.files:
            if stop_after_technical_failure:
                break
            file_state = next(
                state for state in self.store.get_file_rows(run_id)
                if state.source_file_id == file.source_file_id
            )
            batches = self.store.get_batch_rows(run_id, file.source_file_id)
            plans = plans_by_file[file.source_file_id]
            _validate_checkpoint_rows(self.store, run_id, file, file_state, plans, batches)
            if file_state.file_status == "succeeded":
                counts = {"processed": file_state.processed_count, "valid": file_state.valid_count,
                          "warning": file_state.warning_count, "invalid": file_state.invalid_count}
                file_results[file.source_file_id] = _make_file_result(file, "succeeded", counts, 0)
                continue

            with self.store.transaction():
                self.store.start_file(run_id, file)
            policy_blocked = False
            technical_failure = False
            failed_batches = 0
            latest_error: tuple[str, str] | None = None

            for checkpoint in batches:
                if checkpoint.batch_status == "committed":
                    continue
                if checkpoint.batch_status == "failed" and checkpoint.failure_class == "configuration":
                    # A pending business rule or immutable RAW mismatch is not
                    # retried blindly in the same code/contract version.
                    policy_blocked = True
                    failed_batches += 1
                    latest_error = (checkpoint.failure_class, checkpoint.error_code or "configuration_error")
                    continue
                pending_policy = pending_by_file[file.source_file_id].get(checkpoint.source_row_start)
                if (pending_policy is not None
                        and checkpoint.source_row_start == checkpoint.source_row_end):
                    error_code = pending_policy_error_code(pending_policy)
                    with self.store.transaction():
                        self.store.fail_batch(
                            run_id, file.source_file_id, checkpoint.batch_number,
                            "configuration", error_code,
                        )
                    policy_blocked = True
                    failed_batches += 1
                    latest_error = ("configuration", error_code)
                    continue
                try:
                    raw_rows = self.store.raw_batch(file, checkpoint.source_row_start, checkpoint.source_row_end)
                    _validate_raw_range(file, checkpoint, raw_rows)
                    records = [
                        self.transformer(
                            file.table_name,
                            dict(zip(SPEC_BY_FILE[file.file_name].columns, row[2:], strict=True)),
                            int(row[0]),
                            int(row[1]),
                        )
                        for row in raw_rows
                    ]
                    counts = _counts_from_records(records)
                    if counts["processed"] != checkpoint.expected_count:
                        raise RawRangeError("Número de resultados transformados difere da faixa RAW.")
                except UnresolvedTransformationPolicy:
                    raise BatchPlanMismatchError(
                        "Classificação pendente divergiu do plano persistido; lote não foi gravado."
                    ) from None
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    raise InfrastructureFailure("Conexão perdida durante leitura; retomar após reconciliação.") from None
                except Exception:
                    with self.store.transaction():
                        self.store.fail_batch(
                            run_id, file.source_file_id, checkpoint.batch_number,
                            "technical", "batch_processing_error",
                        )
                    technical_failure = True
                    failed_batches += 1
                    latest_error = ("technical", "batch_processing_error")
                    stop_after_technical_failure = True
                    break

                body_complete = False
                try:
                    with self.store.transaction():
                        self.store.start_batch(run_id, file.source_file_id, checkpoint.batch_number)
                        self.store.insert_staging_records(records)
                        self.store.commit_batch(
                            run_id, file.source_file_id, checkpoint.batch_number,
                            counts["processed"], counts["valid"], counts["warning"], counts["invalid"],
                        )
                        body_complete = True
                except (psycopg.OperationalError, psycopg.InterfaceError):
                    if body_complete:
                        raise CommitOutcomeUnknown(
                            "A conexão falhou no commit do lote; reabra a conexão e reconcilie checkpoint/linhas antes de tentar novamente."
                        ) from None
                    raise InfrastructureFailure(
                        "Conexão perdida durante a gravação; reconecte e reconcilie antes de retomar."
                    ) from None
                except AttemptLimitError:
                    raise
                except Exception:
                    if body_complete:
                        raise CommitOutcomeUnknown(
                            "A conexão falhou no commit do lote; reabra a conexão e reconcilie checkpoint/linhas antes de tentar novamente."
                        ) from None
                    try:
                        with self.store.transaction():
                            self.store.fail_batch(
                                run_id, file.source_file_id, checkpoint.batch_number,
                                "technical", "batch_write_error",
                            )
                    except (psycopg.OperationalError, psycopg.InterfaceError):
                        raise InfrastructureFailure(
                            "Conexão perdida durante a gravação; reconecte e reconcilie antes de retomar."
                        ) from None
                    technical_failure = True
                    failed_batches += 1
                    latest_error = ("technical", "batch_write_error")
                    stop_after_technical_failure = True
                    break

            stage_status = self.store.stage_status_counts(file)
            counts = {
                "processed": sum(stage_status.values()),
                "valid": stage_status.get("valid", 0),
                "warning": stage_status.get("warning", 0),
                "invalid": stage_status.get("invalid", 0),
            }
            if stage_status.keys() - {"valid", "warning", "invalid"}:
                raise CheckpointConsistencyError("STAGING contém status fora do contrato.")
            expected_committed = sum(
                batch.expected_count for batch in self.store.get_batch_rows(run_id, file.source_file_id)
                if batch.batch_status == "committed"
            )
            if counts["processed"] != expected_committed:
                raise CheckpointConsistencyError("Contagem STAGING diverge das faixas committed.")
            current_batches = self.store.get_batch_rows(run_id, file.source_file_id)
            all_committed = all(batch.batch_status == "committed" for batch in current_batches)
            if all_committed and counts["processed"] == file.record_count:
                file_status = "succeeded"
                file_failure_class = file_error_code = None
            else:
                file_status = "partial" if counts["processed"] else "failed"
                file_failure_class, file_error_code = latest_error or (
                    ("configuration", "pending_transformation_policy") if policy_blocked
                    else ("technical", "batch_processing_error") if technical_failure
                    else ("configuration", "incomplete_batch_coverage")
                )
            with self.store.transaction():
                self.store.finish_file(
                    run_id, file, file_status, counts,
                    file_failure_class, file_error_code,
                )
            file_results[file.source_file_id] = _make_file_result(
                file, file_status, counts, failed_batches
            )
            if file_failure_class is not None and first_failure_class is None:
                first_failure_class, first_error_code = file_failure_class, file_error_code

        persisted_files = self.store.get_file_rows(run_id)
        by_id = _validate_file_rows(persisted_files, snapshot, run_id)
        aggregate = _count_tuple()
        for file in snapshot.files:
            state = by_id[file.source_file_id]
            for key, value in (
                ("processed", state.processed_count), ("valid", state.valid_count),
                ("warning", state.warning_count), ("invalid", state.invalid_count),
            ):
                aggregate[key] += value
            if file.source_file_id not in file_results:
                file_results[file.source_file_id] = _make_file_result(
                    file, state.file_status,
                    {"processed": state.processed_count, "valid": state.valid_count,
                     "warning": state.warning_count, "invalid": state.invalid_count},
                    sum(batch.batch_status == "failed" for batch in self.store.get_batch_rows(run_id, file.source_file_id)),
                )
            if first_failure_class is None and state.failure_class is not None:
                first_failure_class, first_error_code = state.failure_class, state.error_code

        success = (
            len(persisted_files) == snapshot.expected_file_count
            and all(state.file_status == "succeeded" for state in persisted_files)
            and aggregate["processed"] == snapshot.source_record_count
            and aggregate["processed"] == aggregate["valid"] + aggregate["warning"] + aggregate["invalid"]
        )
        run_status = "succeeded" if success else ("partial" if aggregate["processed"] else "failed")
        if not success and first_failure_class is None:
            first_failure_class, first_error_code = "configuration", "incomplete_run_coverage"
        with self.store.transaction():
            self.store.finish_run(run_id, run_status, aggregate, first_failure_class, first_error_code)
        return RunResult(
            run_id, snapshot.raw_import_run_id, run_status, False,
            snapshot.source_record_count, aggregate["processed"], aggregate["valid"],
            aggregate["warning"], aggregate["invalid"],
            tuple(file_results[file.source_file_id] for file in snapshot.files),
        )


def _validate_raw_range(file: RawFile, batch: BatchPlan,
                        rows: Sequence[tuple[object, ...]]) -> None:
    if len(rows) != batch.expected_count:
        raise RawRangeError("Quantidade de linhas RAW não corresponde à faixa.")
    expected = batch.source_row_start
    for row in rows:
        if len(row) != len(SPEC_BY_FILE[file.file_name].columns) + 2:
            raise RawRangeError("Formato de linha RAW difere do manifesto.")
        if int(row[0]) != file.source_file_id or int(row[1]) != expected:
            raise RawRangeError("source_row_number possui lacuna, duplicidade ou origem incorreta.")
        if any(not isinstance(value, str) for value in row[2:]):
            raise RawRangeError("Valor RAW não chegou como texto preservado.")
        expected += 1
    if expected != batch.source_row_end + 1:
        raise RawRangeError("Faixa lida não termina na linha planejada.")


def run_raw_to_staging(
    connection: psycopg.Connection,
    raw_import_run_id: int,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    root: Path | None = None,
    transformer: Callable[..., StagingRecord] = transform_record,
) -> RunResult:
    """Run on an injected connection, preserving transaction boundaries.

    Psycopg's default ``autocommit=False`` opens implicit transactions for
    reads. Those would turn the runner's explicit per-batch transactions into
    savepoints and defer their commits to the caller. Require an idle
    connection, temporarily enable autocommit so explicit transaction blocks
    commit independently, then restore the caller's setting.
    """
    info = getattr(connection, "info", None)
    if info is None or getattr(info, "dbname", None) != "olist_db" or getattr(info, "host", None) not in {
        "127.0.0.1", "localhost", "::1"
    }:
        raise TransformationRunError("Conexão recusada: destino deve ser olist_db em loopback.")
    if info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise TransformationRunError(
            "Conexão recusada: finalize ou reverta a transação existente antes da transformação."
        )
    original_autocommit = connection.autocommit
    if not original_autocommit:
        connection.autocommit = True
    project_root = root or Path(__file__).resolve().parents[1]
    try:
        return RawToStagingOrchestrator(
            PostgresTransformStore(connection), root=project_root,
            batch_size=batch_size, transformer=transformer,
        ).run(raw_import_run_id)
    finally:
        if not original_autocommit:
            if connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                connection.rollback()
            connection.autocommit = False
