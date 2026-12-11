"""Auditable, fail-closed migration execution for PostgreSQL.

The runner receives an already-open Psycopg connection. It never reads project
credentials or opens a connection itself. Configure the connection with
``autocommit=True`` because migration files own their transactions.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path
import re
from typing import Iterator
from uuid import UUID, uuid4

import psycopg
from psycopg.pq import TransactionStatus


_MIGRATION_NAME = re.compile(r"^[0-9]{3}_[a-z0-9_]+$")
_LOCK_CLASS = 73_037
_LOCK_OBJECT = 1
_BOOTSTRAP_NAME = "000_migration_ledger.sql"
_BOOTSTRAP_ID = "000_migration_ledger"
_LEDGER_COLUMNS = {
    "attempt_id", "migration_id", "file_name", "checksum_sha256",
    "execution_id", "postgres_version", "started_at", "finished_at",
    "status", "error_message", "result_summary",
}


class MigrationLedgerError(RuntimeError):
    """Base exception with messages safe for logs and reports."""


class MigrationBusyError(MigrationLedgerError):
    """Another migration runner currently holds the session advisory lock."""


class MigrationBootstrapConflict(MigrationLedgerError):
    """The ledger bootstrap is incomplete or does not match this runner."""


class MigrationChecksumMismatch(MigrationLedgerError):
    """A registered terminal migration has a different file checksum."""


class MigrationPreviouslyFailed(MigrationLedgerError):
    """A failed attempt requires an explicit retry decision."""


class MigrationInterrupted(MigrationLedgerError):
    """An interrupted attempt requires catalog reconciliation."""


class MigrationExecutionFailed(MigrationLedgerError):
    """The SQL failed; details and potentially sensitive values are withheld."""


class MigrationOutcomeUncertain(MigrationLedgerError):
    """The migration may have committed but its ledger finalization did not."""


@dataclass(frozen=True)
class MigrationResult:
    migration_id: str
    file_name: str
    checksum_sha256: str
    status: str
    execution_id: UUID | None
    started_at: datetime | None
    finished_at: datetime | None


class MigrationLedger:
    """Run SQL migrations once, record attempts, and refuse ambiguous states.

    A session advisory lock serializes runners. Successful and reconciled
    baseline records are immutable terminal states. Failed attempts may be
    retried only with ``retry_failed=True``. Interrupted attempts are marked
    and require an explicit same-checksum retry after operator reconciliation.
    """

    def __init__(
        self,
        connection: psycopg.Connection,
        migration_directory: Path,
        bootstrap_path: Path | None = None,
    ) -> None:
        self.connection = connection
        self.migration_directory = migration_directory.resolve()
        self.bootstrap_path = (bootstrap_path or (
            self.migration_directory / _BOOTSTRAP_NAME
        )).resolve()
        if not connection.autocommit:
            raise MigrationLedgerError(
                "MigrationLedger exige conexão Psycopg com autocommit=True."
            )

    @staticmethod
    def checksum(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _resolve_file(self, path: Path) -> tuple[Path, str, str]:
        candidate = path.resolve() if path.is_absolute() else (
            self.migration_directory / path
        ).resolve()
        if candidate.parent != self.migration_directory:
            raise MigrationLedgerError("Arquivo de migration fora da pasta autorizada.")
        if not candidate.is_file() or candidate.suffix.lower() != ".sql":
            raise MigrationLedgerError("Arquivo SQL de migration inexistente ou inválido.")
        migration_id = candidate.stem
        if not _MIGRATION_NAME.fullmatch(migration_id):
            raise MigrationLedgerError("Nome de migration deve seguir NNN_nome.sql.")
        return candidate, migration_id, self.checksum(candidate)

    @contextmanager
    def _advisory_lock(self) -> Iterator[None]:
        if self.connection.closed:
            raise MigrationLedgerError("Conexão PostgreSQL fechada.")
        if self.connection.info.transaction_status != TransactionStatus.IDLE:
            raise MigrationLedgerError(
                "Conexão possui transação pendente; encerre-a antes da migration."
            )
        acquired = self.connection.execute(
            "SELECT pg_try_advisory_lock(%s, %s)", (_LOCK_CLASS, _LOCK_OBJECT)
        ).fetchone()[0]
        if not acquired:
            raise MigrationBusyError("Outro executor está aplicando migrations.")
        try:
            yield
        finally:
            if not self.connection.closed:
                try:
                    self.connection.execute(
                        "SELECT pg_advisory_unlock(%s, %s)",
                        (_LOCK_CLASS, _LOCK_OBJECT),
                    )
                except psycopg.Error as exc:
                    raise MigrationLedgerError(
                        "Não foi possível confirmar a liberação do advisory lock; descarte a conexão."
                    ) from None

    def _ledger_state(self) -> tuple[bool, bool]:
        schema_exists, table_exists = self.connection.execute(
            """SELECT to_regnamespace('migration_control') IS NOT NULL,
                      to_regclass('migration_control.migration_attempt') IS NOT NULL"""
        ).fetchone()
        return bool(schema_exists), bool(table_exists)

    def _verify_ledger_shape(self) -> None:
        rows = self.connection.execute(
            """SELECT column_name,data_type,character_maximum_length,is_nullable
                 FROM information_schema.columns
                 WHERE table_schema='migration_control'
                   AND table_name='migration_attempt'"""
        ).fetchall()
        expected_types = {
            "attempt_id": ("bigint", None, "NO"),
            "migration_id": ("text", None, "NO"), "file_name": ("text", None, "NO"),
            "checksum_sha256": ("character", 64, "NO"),
            "execution_id": ("uuid", None, "NO"), "postgres_version": ("text", None, "NO"),
            "started_at": ("timestamp with time zone", None, "NO"),
            "finished_at": ("timestamp with time zone", None, "YES"),
            "status": ("text", None, "NO"), "error_message": ("text", None, "YES"),
            "result_summary": ("text", None, "YES"),
        }
        found_types = {row[0]: (row[1], row[2], row[3]) for row in rows}
        if found_types != expected_types or set(found_types) != _LEDGER_COLUMNS:
            raise MigrationBootstrapConflict(
                "Colunas/tipos de migration_control divergem do ledger esperado."
            )
        constraints = self.connection.execute(
            """SELECT conname,contype,convalidated FROM pg_constraint
                 WHERE conrelid='migration_control.migration_attempt'::regclass"""
        ).fetchall()
        expected_constraints = {
            "migration_attempt_pkey": "p",
            "uq_migration_attempt_execution": "u",
            "ck_migration_attempt_id": "c",
            "ck_migration_attempt_checksum": "c",
            "ck_migration_attempt_status": "c",
            "ck_migration_attempt_lifecycle": "c",
        }
        actual_constraints = {
            name: kind for name, kind, _validated in constraints
            if name in expected_constraints
        }
        unexpected_structural = [
            name for name, kind, _validated in constraints
            if name not in expected_constraints and kind != "n"
        ]
        if (actual_constraints != expected_constraints or unexpected_structural
                or any(not validated for name, _kind, validated in constraints
                       if name in expected_constraints)):
            raise MigrationBootstrapConflict(
                "PK/UNIQUE/CHECK do ledger ausente, divergente ou não validada."
            )
        success_index = self.connection.execute(
            """SELECT EXISTS (
                   SELECT 1 FROM pg_index i
                   JOIN pg_class c ON c.oid=i.indexrelid
                   JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname='migration_control'
                     AND c.relname='uq_migration_attempt_terminal'
                     AND i.indisunique AND i.indisvalid AND i.indisready
                     AND i.indpred IS NOT NULL
                     AND pg_get_indexdef(i.indexrelid) LIKE '%(migration_id)%'
                     AND pg_get_expr(i.indpred,i.indrelid) LIKE '%succeeded%'
                     AND pg_get_expr(i.indpred,i.indrelid) LIKE '%baseline_verified%'
               )"""
        ).fetchone()[0]
        history_index = self.connection.execute(
            """SELECT EXISTS (
                   SELECT 1 FROM pg_index i
                   JOIN pg_class c ON c.oid=i.indexrelid
                   JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='migration_control'
                      AND c.relname='idx_migration_attempt_history'
                      AND NOT i.indisunique AND i.indisvalid AND i.indisready
                      AND pg_get_indexdef(i.indexrelid) LIKE '%(migration_id, started_at DESC)%'
               )"""
        ).fetchone()[0]
        if not success_index or not history_index:
            raise MigrationBootstrapConflict(
                "Índice terminal/history do ledger ausente, incompatível ou inválido."
            )

    def _initialize_locked(self) -> None:
        schema_exists, table_exists = self._ledger_state()
        checksum = self.checksum(self.bootstrap_path)
        if not table_exists:
            if schema_exists:
                raise MigrationBootstrapConflict(
                    "Schema migration_control existe sem a tabela do ledger; reconciliação manual necessária."
                )
            execution_id = uuid4()
            try:
                with self.connection.transaction():
                    self.connection.execute(
                        self.bootstrap_path.read_text(encoding="utf-8"),
                        prepare=False,
                    )
                    version = self.connection.execute(
                        "SELECT current_setting('server_version')"
                    ).fetchone()[0]
                    self.connection.execute(
                        """INSERT INTO migration_control.migration_attempt
                               (migration_id,file_name,checksum_sha256,execution_id,
                                postgres_version,started_at,finished_at,status,result_summary)
                             VALUES (%s,%s,%s,%s,%s,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,
                                     'succeeded','ledger bootstrap committed atomically')""",
                        (_BOOTSTRAP_ID, _BOOTSTRAP_NAME, checksum, execution_id, version),
                    )
            except psycopg.Error as exc:
                raise MigrationBootstrapConflict(
                    "Bootstrap do ledger falhou; a transação foi revertida."
                ) from None
        self._verify_ledger_shape()
        row = self.connection.execute(
            """SELECT checksum_sha256,status FROM migration_control.migration_attempt
                 WHERE migration_id=%s AND status='succeeded'""",
            (_BOOTSTRAP_ID,),
        ).fetchone()
        if row is None or row[0].strip() != checksum:
            raise MigrationBootstrapConflict(
                "Registro/checksum do bootstrap ausente ou divergente; não execute migrations."
            )

    def initialize(self) -> None:
        """Create and record bootstrap atomically, or validate existing state."""
        with self._advisory_lock():
            self._initialize_locked()

    def _terminal_record(self, migration_id: str):
        return self.connection.execute(
            """SELECT file_name,checksum_sha256,execution_id,started_at,finished_at,status
                 FROM migration_control.migration_attempt
                 WHERE migration_id=%s AND status IN ('succeeded','baseline_verified')""",
            (migration_id,),
        ).fetchone()

    def apply_file(
        self,
        path: Path,
        *,
        retry_failed: bool = False,
        retry_interrupted: bool = False,
    ) -> MigrationResult:
        candidate, migration_id, checksum = self._resolve_file(path)
        if migration_id == _BOOTSTRAP_ID:
            self.initialize()
            return MigrationResult(
                migration_id, candidate.name, checksum, "already_registered",
                None, None, None,
            )
        with self._advisory_lock():
            self._initialize_locked()
            terminal = self._terminal_record(migration_id)
            if terminal is not None:
                if terminal[1].strip() != checksum:
                    raise MigrationChecksumMismatch(
                        f"Checksum divergente para migration terminal {migration_id}."
                    )
                return MigrationResult(
                    migration_id, terminal[0], checksum, str(terminal[5]),
                    terminal[2], terminal[3], terminal[4],
                )

            attempts = self.connection.execute(
                """SELECT attempt_id,checksum_sha256,status FROM migration_control.migration_attempt
                     WHERE migration_id=%s AND status IN ('running','failed','interrupted')
                     ORDER BY attempt_id""",
                (migration_id,),
            ).fetchall()
            running = [row for row in attempts if row[2] == "running"]
            if running:
                self.connection.execute(
                    """UPDATE migration_control.migration_attempt
                          SET status='interrupted',finished_at=CURRENT_TIMESTAMP,
                              error_message='Previous attempt ended without a terminal result; reconcile catalog.'
                        WHERE migration_id=%s AND status='running'""",
                    (migration_id,),
                )
                if not retry_interrupted:
                    raise MigrationInterrupted(
                        f"Migration {migration_id} tinha execução interrompida; reconcilie o catálogo antes de retry."
                    )
                if any(row[1].strip() != checksum for row in running):
                    raise MigrationChecksumMismatch(
                        f"Checksum mudou durante execução interrompida de {migration_id}."
                    )
            failed = [row for row in attempts if row[2] == "failed"]
            if failed and not retry_failed:
                raise MigrationPreviouslyFailed(
                    f"Migration {migration_id} possui tentativa falha; retry explícito necessário."
                )
            interrupted = [row for row in attempts if row[2] == "interrupted"]
            if interrupted and not (retry_interrupted or running):
                raise MigrationInterrupted(
                    f"Migration {migration_id} requer reconciliação antes de retry."
                )
            if interrupted and any(row[1].strip() != checksum for row in interrupted):
                raise MigrationChecksumMismatch(
                    f"Checksum mudou após interrupção de {migration_id}; revisão humana necessária."
                )

            execution_id = uuid4()
            version = self.connection.execute(
                "SELECT current_setting('server_version')"
            ).fetchone()[0]
            started = self.connection.execute(
                """INSERT INTO migration_control.migration_attempt
                       (migration_id,file_name,checksum_sha256,execution_id,postgres_version,
                        started_at,status)
                     VALUES (%s,%s,%s,%s,%s,CURRENT_TIMESTAMP,'running')
                     RETURNING started_at""",
                (migration_id, candidate.name, checksum, execution_id, version),
            ).fetchone()[0]

            try:
                self.connection.execute(
                    candidate.read_text(encoding="utf-8"), prepare=False
                )
            except Exception as exc:
                if not self.connection.closed:
                    try:
                        self.connection.rollback()
                    except psycopg.Error:
                        pass
                sqlstate = getattr(exc, "sqlstate", None)
                uncertain = self.connection.closed or sqlstate is None
                state = "interrupted" if uncertain else "failed"
                safe_error = (
                    "Migration outcome uncertain; reconcile catalog before retry."
                    if uncertain else
                    f"PostgreSQL execution failed (SQLSTATE {sqlstate}); details withheld."
                )
                try:
                    with self.connection.transaction():
                        self.connection.execute(
                            """UPDATE migration_control.migration_attempt
                                  SET status=%s,finished_at=CURRENT_TIMESTAMP,error_message=%s
                                WHERE execution_id=%s AND status='running'""",
                            (state, safe_error, execution_id),
                        )
                except psycopg.Error:
                    # A still-running record deliberately forces reconciliation.
                    pass
                if uncertain:
                    raise MigrationOutcomeUncertain(
                        f"Resultado da migration {migration_id} incerto; verifique o catálogo."
                    ) from None
                raise MigrationExecutionFailed(
                    f"Migration {migration_id} falhou; SQLSTATE {sqlstate}."
                ) from None

            try:
                with self.connection.transaction():
                    finalized = self.connection.execute(
                        """UPDATE migration_control.migration_attempt
                              SET status='succeeded',finished_at=CURRENT_TIMESTAMP,
                                  result_summary='SQL completed; migration transaction committed.'
                            WHERE execution_id=%s AND status='running'""",
                        (execution_id,),
                    )
                    if finalized.rowcount != 1:
                        raise psycopg.OperationalError(
                            "Migration ledger attempt was not in running state."
                        )
            except psycopg.Error:
                raise MigrationOutcomeUncertain(
                    f"Migration {migration_id} executada, mas ledger não confirmou sucesso; reconcilie."
                ) from None
            finished = self.connection.execute(
                "SELECT finished_at FROM migration_control.migration_attempt WHERE execution_id=%s",
                (execution_id,),
            ).fetchone()[0]
            return MigrationResult(
                migration_id, candidate.name, checksum, "succeeded", execution_id,
                started, finished,
            )

    def register_baseline(self, path: Path, evidence_reference: str) -> MigrationResult:
        """Record an observed structure without claiming historical execution."""
        candidate, migration_id, checksum = self._resolve_file(path)
        evidence = evidence_reference.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}", evidence):
            raise MigrationLedgerError(
                "Referência de evidência deve ser um identificador técnico opaco (máximo 128 caracteres)."
            )
        with self._advisory_lock():
            self._initialize_locked()
            terminal = self._terminal_record(migration_id)
            if terminal is not None:
                if terminal[1].strip() != checksum:
                    raise MigrationChecksumMismatch(
                        f"Checksum divergente para migration terminal {migration_id}."
                    )
                return MigrationResult(
                    migration_id, terminal[0], checksum, str(terminal[5]),
                    terminal[2], terminal[3], terminal[4],
                )
            if self.connection.execute(
                """SELECT EXISTS(SELECT 1 FROM migration_control.migration_attempt
                     WHERE migration_id=%s AND status IN ('running','failed','interrupted'))""",
                (migration_id,),
            ).fetchone()[0]:
                raise MigrationInterrupted(
                    f"Migration {migration_id} possui tentativa não terminal; reconcilie primeiro."
                )
            execution_id = uuid4()
            version = self.connection.execute(
                "SELECT current_setting('server_version')"
            ).fetchone()[0]
            now = self.connection.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
            self.connection.execute(
                """INSERT INTO migration_control.migration_attempt
                       (migration_id,file_name,checksum_sha256,execution_id,postgres_version,
                        started_at,finished_at,status,result_summary)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,'baseline_verified',%s)""",
                (migration_id,candidate.name,checksum,execution_id,version,now,now,
                 f"Observed baseline; execution history not asserted. Evidence: {evidence}"),
            )
            return MigrationResult(
                migration_id,candidate.name,checksum,"baseline_verified",execution_id,now,now
            )

    def history(self, migration_id: str | None = None) -> list[tuple[object, ...]]:
        if self.connection.info.transaction_status != TransactionStatus.IDLE:
            raise MigrationLedgerError("Conexão possui transação pendente; encerre-a antes de consultar history.")
        if not self._ledger_state()[1]:
            raise MigrationBootstrapConflict("Ledger ainda não inicializada; history não executa DDL automaticamente.")
        self._verify_ledger_shape()
        if migration_id is None:
            return self.connection.execute(
                """SELECT migration_id,file_name,checksum_sha256,execution_id,
                          postgres_version,started_at,finished_at,status,error_message,result_summary
                     FROM migration_control.migration_attempt ORDER BY attempt_id"""
            ).fetchall()
        return self.connection.execute(
            """SELECT migration_id,file_name,checksum_sha256,execution_id,
                      postgres_version,started_at,finished_at,status,error_message,result_summary
                 FROM migration_control.migration_attempt WHERE migration_id=%s ORDER BY attempt_id""",
            (migration_id,),
        ).fetchall()

