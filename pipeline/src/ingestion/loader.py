"""Audited, per-file transactional loader for the RAW PostgreSQL schema."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypeVar
from zipfile import ZipFile

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from .archive import (
    ArchiveFileReport,
    ArchiveReport,
    _member_sha256,
    inspect_archive,
    parse_csv,
)
from .config import DatabaseSettings
from .manifest import SPEC_BY_FILE, TableSpec


class ImportSafetyError(RuntimeError):
    """Import stopped because existing audit or source data is inconsistent."""


@dataclass(frozen=True)
class FileLoadResult:
    file_name: str
    status: str
    source_records: int
    loaded_records: int


@dataclass(frozen=True)
class LoadResult:
    status: str
    run_id: int | None
    already_succeeded: bool
    files: tuple[FileLoadResult, ...]


T = TypeVar("T")


def normalize_constraint_definition(definition: str) -> str:
    """Normalize only formatting/case from PostgreSQL's canonical deparser."""
    return " ".join(definition.lower().split())


def expected_check_definitions() -> dict[str, tuple[str, ...]]:
    """Canonical CHECK definitions matching the approved RAW DDL on PostgreSQL 18."""
    definitions = {
        "import_run": (
            "CHECK ((archive_sha256 ~ '^[0-9a-f]{64}$'::text))",
            "CHECK ((run_status = ANY (ARRAY['running'::text, 'succeeded'::text, 'partial'::text, 'failed'::text])))",
            "CHECK ((expected_file_count >= 0))",
            "CHECK ((source_record_count >= 0))",
            "CHECK ((loaded_record_count >= 0))",
            "CHECK (((finished_at IS NULL) OR (finished_at >= started_at)))",
        ),
        "source_file": (
            "CHECK ((source_sha256 ~ '^[0-9a-f]{64}$'::text))",
            "CHECK ((source_uncompressed_size_bytes >= 0))",
            "CHECK ((source_record_count >= 0))",
            "CHECK ((length(source_delimiter) = 1))",
            "CHECK ((jsonb_typeof(source_headers) = 'array'::text))",
        ),
        "import_file_run": (
            "CHECK (((source_sha256 IS NULL) OR (source_sha256 ~ '^[0-9a-f]{64}$'::text)))",
            "CHECK ((run_status = ANY (ARRAY['pending'::text, 'loading'::text, 'loaded'::text, 'skipped'::text, 'failed'::text])))",
            "CHECK ((source_record_count >= 0))",
            "CHECK ((loaded_record_count >= 0))",
            "CHECK (((finished_at IS NULL) OR (finished_at >= started_at)))",
        ),
    }
    for spec in SPEC_BY_FILE.values():
        definitions[spec.table_name] = ("CHECK ((source_row_number > 0))",)
    return {
        table_name: tuple(normalize_constraint_definition(item) for item in checks)
        for table_name, checks in definitions.items()
    }


def validate_check_definitions(actual: dict[str, list[str]]) -> None:
    """Compare full normalized CHECK definitions, including duplicates and extras."""
    from collections import Counter

    expected = expected_check_definitions()
    normalized = {
        table_name: Counter(normalize_constraint_definition(item) for item in checks)
        for table_name, checks in actual.items()
    }
    expected_counts = {
        table_name: Counter(checks) for table_name, checks in expected.items()
    }
    if normalized != expected_counts:
        raise ImportSafetyError("Definições completas de CHECK divergem do DDL aprovado.")


def run_in_transaction(connection: psycopg.Connection, operation: Callable[[], T]) -> T:
    """Run one operation atomically; an exception makes Psycopg roll it back."""
    with connection.transaction():
        return operation()


def build_copy_statement(spec: TableSpec) -> sql.Composed:
    """Build COPY only from the reviewed manifest, with safely quoted identifiers."""
    columns = ("source_file_id", "source_row_number", *spec.columns)
    return sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier("raw", spec.table_name),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
    )


def action_for_run_status(status: str) -> str:
    """Translate an audited state into a safe no-op, resume, or rejection."""
    if status == "succeeded":
        return "already_succeeded"
    if status in {"running", "partial", "failed"}:
        return "resume_after_validation"
    raise ImportSafetyError("Estado de execução anterior não reconhecido; carga interrompida.")


def should_process_file(status: str) -> bool:
    """Only pending/failed files can be attempted; completed files are never recopied."""
    if status in {"loaded", "skipped"}:
        return False
    if status in {"pending", "failed"}:
        return True
    raise ImportSafetyError(
        f"Arquivo ficou em estado '{status}'; repetição automática recusada."
    )


def _raw_table_count(
    connection: psycopg.Connection, table_name: str, source_file_id: int
) -> int:
    query = sql.SQL("SELECT count(*) FROM {} WHERE source_file_id = %s").format(
        sql.Identifier("raw", table_name)
    )
    with connection.cursor() as cursor:
        cursor.execute(query, (source_file_id,))
        return int(cursor.fetchone()[0])


def _verify_target_database(connection: psycopg.Connection) -> None:
    """Check target identity, table layout, audit types, keys, and safety checks."""
    audit_column_types = {
        "import_run": {
            "run_id": ("bigint", None, "NO", "YES", "ALWAYS", False),
            "archive_name": ("text", None, "NO", "NO", None, False),
            "archive_sha256": ("character", 64, "NO", "NO", None, False),
            "run_status": ("text", None, "NO", "NO", None, False),
            "started_at": ("timestamp with time zone", None, "NO", "NO", None, True),
            "finished_at": ("timestamp with time zone", None, "YES", "NO", None, False),
            "expected_file_count": ("integer", None, "YES", "NO", None, False),
            "source_record_count": ("bigint", None, "YES", "NO", None, False),
            "loaded_record_count": ("bigint", None, "YES", "NO", None, False),
            "error_summary": ("text", None, "YES", "NO", None, False),
        },
        "source_file": {
            "source_file_id": ("bigint", None, "NO", "YES", "ALWAYS", False),
            "source_file_name": ("text", None, "NO", "NO", None, False),
            "source_sha256": ("character", 64, "NO", "NO", None, False),
            "source_uncompressed_size_bytes": ("bigint", None, "YES", "NO", None, False),
            "source_record_count": ("bigint", None, "NO", "NO", None, False),
            "source_encoding": ("text", None, "NO", "NO", None, False),
            "source_delimiter": ("text", None, "NO", "NO", None, False),
            "source_headers": ("jsonb", None, "NO", "NO", None, False),
            "registered_at": ("timestamp with time zone", None, "NO", "NO", None, True),
        },
        "import_file_run": {
            "run_id": ("bigint", None, "NO", "NO", None, False),
            "source_file_name": ("text", None, "NO", "NO", None, False),
            "source_file_id": ("bigint", None, "YES", "NO", None, False),
            "source_sha256": ("character", 64, "YES", "NO", None, False),
            "run_status": ("text", None, "NO", "NO", None, False),
            "source_record_count": ("bigint", None, "YES", "NO", None, False),
            "loaded_record_count": ("bigint", None, "YES", "NO", None, False),
            "started_at": ("timestamp with time zone", None, "NO", "NO", None, True),
            "finished_at": ("timestamp with time zone", None, "YES", "NO", None, False),
            "error_summary": ("text", None, "YES", "NO", None, False),
        },
    }
    audit_tables = tuple(audit_column_types)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), current_setting('server_version_num')::integer"
        )
        database_name, version_number = cursor.fetchone()
        cursor.execute(
            """SELECT table_schema, count(*)
                 FROM information_schema.tables
                WHERE table_type = 'BASE TABLE'
                  AND table_schema IN ('raw', 'staging', 'curated')
                GROUP BY table_schema"""
        )
        table_counts = dict(cursor.fetchall())
        cursor.execute(
            """SELECT table_name, column_name, data_type, character_maximum_length,
                      is_nullable, is_identity, identity_generation, column_default
                 FROM information_schema.columns
                WHERE table_schema = 'raw'"""
        )
        raw_columns: dict[str, dict[str, tuple[str, str]]] = {}
        audit_columns: dict[str, dict[str, tuple[object, ...]]] = {}
        for (
            table_name, column_name, data_type, character_length, is_nullable,
            is_identity, identity_generation, column_default,
        ) in cursor.fetchall():
            raw_columns.setdefault(table_name, {})[column_name] = (data_type, is_nullable)
            if table_name in audit_column_types:
                audit_columns.setdefault(table_name, {})[column_name] = (
                    data_type, character_length, is_nullable, is_identity,
                    identity_generation, column_default is not None,
                )

        cursor.execute(
            """SELECT target.relname, constraint_row.contype::text,
                      constraint_row.convalidated,
                      ARRAY(
                          SELECT attribute.attname::text
                            FROM unnest(constraint_row.conkey) WITH ORDINALITY AS key(attnum, position)
                            JOIN pg_attribute AS attribute
                              ON attribute.attrelid = constraint_row.conrelid
                             AND attribute.attnum = key.attnum
                           ORDER BY key.position
                      ) AS column_names,
                      referenced_namespace.nspname,
                      referenced.relname,
                      ARRAY(
                          SELECT attribute.attname::text
                            FROM unnest(constraint_row.confkey) WITH ORDINALITY AS key(attnum, position)
                            JOIN pg_attribute AS attribute
                              ON attribute.attrelid = constraint_row.confrelid
                             AND attribute.attnum = key.attnum
                           ORDER BY key.position
                      ) AS referenced_columns,
                      pg_get_constraintdef(constraint_row.oid)
                 FROM pg_constraint AS constraint_row
                 JOIN pg_class AS target ON target.oid = constraint_row.conrelid
                 JOIN pg_namespace AS namespace ON namespace.oid = target.relnamespace
                 LEFT JOIN pg_class AS referenced ON referenced.oid = constraint_row.confrelid
                 LEFT JOIN pg_namespace AS referenced_namespace
                   ON referenced_namespace.oid = referenced.relnamespace
                WHERE namespace.nspname = 'raw'
                  AND target.relname::text = ANY(%s)""",
            ([*audit_tables, *(spec.table_name for spec in SPEC_BY_FILE.values())],),
        )
        constraints = cursor.fetchall()
    if database_name != "olist_db":
        raise ImportSafetyError("Conexão não está no banco aprovado; nenhuma carga iniciada.")
    if not 180000 <= int(version_number) < 190000:
        raise ImportSafetyError("Servidor não pertence à série PostgreSQL 18.")
    if table_counts != {"raw": 12, "staging": 9, "curated": 9}:
        raise ImportSafetyError(
            "Schemas/tabelas divergem da estrutura validada; nenhuma carga iniciada."
        )
    for spec in SPEC_BY_FILE.values():
        expected_columns = {
            "source_file_id": ("bigint", "NO"),
            "source_row_number": ("bigint", "NO"),
            "ingested_at": ("timestamp with time zone", "NO"),
            **{column: ("text", "NO") for column in spec.columns},
        }
        if raw_columns.get(spec.table_name) != expected_columns:
            raise ImportSafetyError(
                f"Colunas/tipos RAW de {spec.file_name} divergem do DDL; carga interrompida."
            )

    for table_name, expected in audit_column_types.items():
        actual = audit_columns.get(table_name, {})
        if set(actual) != set(expected):
            raise ImportSafetyError(
                f"Colunas da tabela de auditoria {table_name} divergem do DDL."
            )
        for column_name, expected_definition in expected.items():
            actual_definition = actual[column_name]
            if actual_definition[:5] != expected_definition[:5]:
                raise ImportSafetyError(
                    f"Tipo/NULL/identity em {table_name}.{column_name} diverge do DDL."
                )
            if expected_definition[5] and not actual_definition[5]:
                raise ImportSafetyError(
                    f"Default temporal de {table_name}.{column_name} ausente."
                )

    if any(not row[2] for row in constraints):
        raise ImportSafetyError("Há constraints não validadas pelo PostgreSQL.")

    signatures = {
        (
            table_name, kind, tuple(column_names), referenced_schema,
            referenced_table, tuple(referenced_columns or ()),
        )
        for (
            table_name, kind, _validated, column_names, referenced_schema,
            referenced_table, referenced_columns, _definition,
        ) in constraints
        if kind in {"p", "f", "u"}
    }
    expected_signatures = {
        ("import_run", "p", ("run_id",), None, None, ()),
        ("source_file", "p", ("source_file_id",), None, None, ()),
        (
            "source_file", "u", ("source_file_name", "source_sha256"), None, None, (),
        ),
        (
            "import_file_run", "p", ("run_id", "source_file_name"), None, None, (),
        ),
        ("import_file_run", "f", ("run_id",), "raw", "import_run", ("run_id",)),
        (
            "import_file_run", "f", ("source_file_id",), "raw", "source_file", ("source_file_id",),
        ),
    }
    for spec in SPEC_BY_FILE.values():
        expected_signatures.add(
            (
                spec.table_name, "p", ("source_file_id", "source_row_number"), None, None, (),
            )
        )
        expected_signatures.add(
            (
                spec.table_name, "f", ("source_file_id",), "raw", "source_file",
                ("source_file_id",),
            )
        )
    if signatures != expected_signatures:
        raise ImportSafetyError(
            "PK/FK/UNIQUE divergem do DDL ou FK referencia schema/tabela incorretos."
        )

    checks_by_table: dict[str, list[str]] = {}
    for (
        table_name, kind, _validated, _columns, _ref_schema, _ref_table,
        _ref_columns, definition,
    ) in constraints:
        if kind == "c":
            checks_by_table.setdefault(table_name, []).append(definition)
    validate_check_definitions(checks_by_table)


def _verify_registered_source(
    connection: psycopg.Connection,
    file_report: ArchiveFileReport,
    source_file_id: int,
    expected_statuses: tuple[str, ...] = ("loaded",),
) -> None:
    spec = SPEC_BY_FILE[file_report.file_name]
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT source_file_name, source_sha256, source_record_count,
                      source_encoding, source_delimiter, source_headers,
                      source_uncompressed_size_bytes
                 FROM raw.source_file WHERE source_file_id = %s""",
            (source_file_id,),
        )
        source = cursor.fetchone()
        cursor.execute(
            """SELECT count(*) FROM raw.import_file_run
                 WHERE source_file_id = %s AND run_status = ANY(%s)
                   AND source_sha256 = %s AND source_record_count = %s
                   AND loaded_record_count = %s""",
            (
                source_file_id,
                list(expected_statuses),
                file_report.sha256,
                file_report.record_count,
                file_report.record_count,
            ),
        )
        audited_successes = int(cursor.fetchone()[0])

    if source is None:
        raise ImportSafetyError("Auditoria aponta para uma origem inexistente.")
    expected_headers = list(file_report.headers)
    if (
        source[0] != file_report.file_name
        or source[1].strip() != file_report.sha256
        or source[2] != file_report.record_count
        or source[3] != "UTF-8"
        or source[4] != ","
        or source[5] != expected_headers
        or source[6] != file_report.uncompressed_size_bytes
        or audited_successes < 1
    ):
        raise ImportSafetyError(
            f"Auditoria/metadados de {file_report.file_name} não conferem; carga interrompida."
        )
    if _raw_table_count(connection, spec.table_name, source_file_id) != file_report.record_count:
        raise ImportSafetyError(
            f"Contagem RAW de {file_report.file_name} diverge da auditoria; carga interrompida."
        )


def _validate_completed_run(
    connection: psycopg.Connection,
    run_id: int,
    file_reports: tuple[ArchiveFileReport, ...],
) -> tuple[FileLoadResult, ...]:
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT run_status, expected_file_count, source_record_count,
                      loaded_record_count
                 FROM raw.import_run WHERE run_id = %s""",
            (run_id,),
        )
        run_summary = cursor.fetchone()
        cursor.execute(
            """SELECT source_file_name, source_file_id, source_sha256,
                      run_status, source_record_count, loaded_record_count
                 FROM raw.import_file_run WHERE run_id = %s""",
            (run_id,),
        )
        states = {row[0]: row[1:] for row in cursor.fetchall()}

    if run_summary is None:
        raise ImportSafetyError("Execução de auditoria inexistente; carga interrompida.")
    if set(states) != {report.file_name for report in file_reports}:
        raise ImportSafetyError("Auditoria de arquivos incompleta; carga interrompida.")

    results: list[FileLoadResult] = []
    for report in file_reports:
        source_id, checksum, status, source_count, loaded_count = states[report.file_name]
        if checksum != report.sha256:
            raise ImportSafetyError(
                f"Checksum auditado de {report.file_name} diverge; carga interrompida."
            )
        if status in {"loaded", "skipped"}:
            if source_id is None or source_count != report.record_count:
                raise ImportSafetyError(
                    f"Auditoria de {report.file_name} não confere; carga interrompida."
                )
            _verify_registered_source(connection, report, source_id)
            expected_loaded = report.record_count if status == "loaded" else 0
            if loaded_count != expected_loaded:
                raise ImportSafetyError(
                    f"Contagem auditada de {report.file_name} diverge; carga interrompida."
                )
            results.append(FileLoadResult(report.file_name, status, report.record_count, loaded_count))
        elif status in {"pending", "failed"}:
            if source_id is not None or loaded_count not in (None, 0):
                raise ImportSafetyError(
                    f"Estado incompleto de {report.file_name} contém dados não reconciliados."
                )
            if status == "failed":
                with connection.cursor() as cursor:
                    cursor.execute(
                        """SELECT source_file_id FROM raw.source_file
                             WHERE source_file_name = %s AND source_sha256 = %s""",
                        (report.file_name, report.sha256),
                    )
                    existing = cursor.fetchone()
                if existing is not None:
                    # A same-checksum source must be proven complete before it can be skipped.
                    _verify_registered_source(connection, report, existing[0])
            else:
                if source_count not in (None, report.record_count):
                    raise ImportSafetyError(
                        f"Contagem pendente de {report.file_name} diverge; carga interrompida."
                    )
            results.append(FileLoadResult(report.file_name, status, report.record_count, 0))
        else:
            # A committed "loading" state cannot be produced by this loader. It may
            # represent a manual or older process and must be reviewed explicitly.
            raise ImportSafetyError(
                f"{report.file_name} ficou em estado '{status}'; retomada automática recusada."
            )

    expected_total = sum(report.record_count for report in file_reports)
    loaded_total = sum(item.loaded_records for item in results)
    run_status, expected_files, source_total, loaded_total_audited = run_summary
    if (
        expected_files != len(file_reports)
        or source_total != expected_total
    ):
        raise ImportSafetyError("Contagens da execução divergem dos arquivos auditados.")

    completed_count = sum(item.status in {"loaded", "skipped"} for item in results)
    failed_count = sum(item.status == "failed" for item in results)
    incomplete_count = sum(item.status in {"pending", "loading"} for item in results)
    terminal_status = run_status in {"succeeded", "partial", "failed"}
    if run_status == "succeeded":
        state_is_consistent = completed_count == len(results) and failed_count == 0
    elif run_status == "partial":
        state_is_consistent = completed_count > 0 and failed_count > 0 and incomplete_count == 0
    elif run_status == "failed":
        state_is_consistent = failed_count == len(results) and incomplete_count == 0
    elif run_status == "running":
        state_is_consistent = True
    else:
        state_is_consistent = False
    if not state_is_consistent:
        raise ImportSafetyError(
            f"Estado geral '{run_status}' não corresponde aos estados por arquivo."
        )

    if terminal_status and loaded_total_audited != loaded_total:
        raise ImportSafetyError(
            "Contagem agregada terminal diverge da auditoria por arquivo."
        )
    if run_status == "running" and loaded_total_audited is not None:
        # An interrupted retry can commit more files than the previous aggregate
        # summary recorded. Per-file counts remain authoritative during resume.
        if loaded_total_audited > loaded_total:
            raise ImportSafetyError(
                "Contagem agregada supera as linhas carregadas auditadas por arquivo."
            )
    return tuple(results)


def _create_run(
    connection: psycopg.Connection, report: ArchiveReport
) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO raw.import_run
                   (archive_name, archive_sha256, run_status, expected_file_count,
                    source_record_count)
                 VALUES (%s, %s, 'running', %s, %s)
                 RETURNING run_id""",
            (
                report.archive_name,
                report.archive_sha256,
                len(report.files),
                sum(item.record_count for item in report.files),
            ),
        )
        run_id = int(cursor.fetchone()[0])
        cursor.executemany(
            """INSERT INTO raw.import_file_run
                   (run_id, source_file_name, source_sha256, run_status,
                    source_record_count, loaded_record_count)
                 VALUES (%s, %s, %s, 'pending', %s, 0)""",
            [
                (run_id, item.file_name, item.sha256, item.record_count)
                for item in report.files
            ],
        )
    return run_id


def _copy_source_file(
    connection: psycopg.Connection,
    archive: ZipFile,
    report: ArchiveFileReport,
    run_id: int,
) -> FileLoadResult:
    spec = SPEC_BY_FILE[report.file_name]
    with connection.cursor() as cursor:
        cursor.execute(
            """UPDATE raw.import_file_run
                  SET run_status = 'loading', source_file_id = NULL,
                      source_sha256 = %s, source_record_count = %s,
                      loaded_record_count = 0, started_at = CURRENT_TIMESTAMP,
                      finished_at = NULL, error_summary = NULL
                WHERE run_id = %s AND source_file_name = %s""",
            (report.sha256, report.record_count, run_id, report.file_name),
        )
        cursor.execute(
            """SELECT source_file_id, source_record_count
                 FROM raw.source_file
                WHERE source_file_name = %s AND source_sha256 = %s
                FOR UPDATE""",
            (report.file_name, report.sha256),
        )
        existing = cursor.fetchone()

    if existing is not None:
        source_file_id, prior_count = int(existing[0]), int(existing[1])
        _verify_registered_source(connection, report, source_file_id)
        if prior_count != report.record_count:
            raise ImportSafetyError(
                f"Metadados de origem de {report.file_name} divergem; arquivo não foi carregado."
            )
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE raw.import_file_run
                      SET source_file_id = %s, run_status = 'skipped',
                          loaded_record_count = 0, finished_at = CURRENT_TIMESTAMP
                    WHERE run_id = %s AND source_file_name = %s""",
                (source_file_id, run_id, report.file_name),
            )
        return FileLoadResult(report.file_name, "skipped", report.record_count, 0)

    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO raw.source_file
                   (source_file_name, source_sha256, source_uncompressed_size_bytes,
                    source_record_count, source_encoding, source_delimiter, source_headers)
                 VALUES (%s, %s, %s, %s, 'UTF-8', ',', %s)
                 RETURNING source_file_id""",
            (
                report.file_name,
                report.sha256,
                report.uncompressed_size_bytes,
                report.record_count,
                Jsonb(list(report.headers)),
            ),
        )
        source_file_id = int(cursor.fetchone()[0])

    if _member_sha256(archive, report.member_name) != report.sha256:
        raise ImportSafetyError(f"Checksum mudou para {report.file_name}; arquivo não carregado.")

    copy_statement = build_copy_statement(spec)
    copied = 0
    import io

    with archive.open(report.member_name, "r") as binary:
        with io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as text:
            headers, rows = parse_csv(text, spec)
            if headers != report.headers:
                raise ImportSafetyError(f"Cabeçalho mudou para {report.file_name}.")
            with connection.cursor() as cursor:
                with cursor.copy(copy_statement) as copy:
                    for logical_number, values in rows:
                        # CSV parser output is strings; empty cells stay '' and tokens
                        # such as NULL or backslash-N are not converted to None.
                        copy.write_row((source_file_id, logical_number, *values))
                        copied += 1
    if copied != report.record_count:
        raise ImportSafetyError(
            f"Contagem durante COPY diverge para {report.file_name}; transação revertida."
        )

    actual_count = _raw_table_count(connection, spec.table_name, source_file_id)
    if actual_count != report.record_count:
        raise ImportSafetyError(
            f"Contagem RAW diverge para {report.file_name}; transação revertida."
        )
    with connection.cursor() as cursor:
        cursor.execute(
            """UPDATE raw.import_file_run
                  SET source_file_id = %s, run_status = 'loaded',
                      loaded_record_count = %s, finished_at = CURRENT_TIMESTAMP,
                      error_summary = NULL
                WHERE run_id = %s AND source_file_name = %s""",
            (source_file_id, copied, run_id, report.file_name),
        )
    return FileLoadResult(report.file_name, "loaded", report.record_count, copied)


def _record_file_failure(
    connection: psycopg.Connection, run_id: int, file_name: str, checksum: str,
    record_count: int, exception: Exception,
) -> None:
    # Store only a technical class/code, never the rejected CSV row or exception text.
    safe_summary = f"load_failed:{type(exception).__name__}"
    with connection.cursor() as cursor:
        cursor.execute(
            """UPDATE raw.import_file_run
                  SET source_file_id = NULL, source_sha256 = %s,
                      run_status = 'failed', source_record_count = %s,
                      loaded_record_count = 0, finished_at = CURRENT_TIMESTAMP,
                      error_summary = %s
                WHERE run_id = %s AND source_file_name = %s""",
            (checksum, record_count, safe_summary, run_id, file_name),
        )


def load_archive(report: ArchiveReport, settings: DatabaseSettings) -> LoadResult:
    """Load the validated archive; callers must explicitly select --load."""
    # Revalidate immediately before opening a write-capable database connection.
    current = inspect_archive(report.archive_path)
    if (
        current.archive_sha256 != report.archive_sha256
        or tuple((f.file_name, f.sha256, f.record_count) for f in current.files)
        != tuple((f.file_name, f.sha256, f.record_count) for f in report.files)
    ):
        raise ImportSafetyError("ZIP mudou após a validação; nenhuma carga foi iniciada.")

    results: list[FileLoadResult] = []
    # Autocommit keeps read checks outside a long implicit transaction. Every
    # audit write and every file COPY is then bounded by explicit transaction().
    with psycopg.connect(**settings.connection_kwargs(), autocommit=True) as connection:
        _verify_target_database(connection)
        # One global session lock serializes importer instances and closes the race
        # between idempotency checks and the unique source-file registration.
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_lock(hashtextextended(%s, 0))",
                ("olist.raw.importer.v1",),
            )
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT run_id, run_status FROM raw.import_run
                         WHERE archive_sha256 = %s AND run_status = 'succeeded'
                         ORDER BY run_id DESC LIMIT 1""",
                    (report.archive_sha256,),
                )
                completed = cursor.fetchone()
            if completed:
                run_id = int(completed[0])
                if action_for_run_status(completed[1]) != "already_succeeded":
                    raise ImportSafetyError("Execução concluída não pôde ser validada.")
                results = list(_validate_completed_run(connection, run_id, report.files))
                return LoadResult("succeeded", run_id, True, tuple(results))

            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT run_id, run_status FROM raw.import_run
                         WHERE archive_sha256 = %s
                         ORDER BY run_id DESC LIMIT 1""",
                    (report.archive_sha256,),
                )
                previous = cursor.fetchone()

            if previous:
                run_id = int(previous[0])
                action = action_for_run_status(previous[1])
                if action != "resume_after_validation":
                    raise ImportSafetyError("Execução anterior não pôde ser retomada.")
                current_states = _validate_completed_run(connection, run_id, report.files)
                by_name = {item.file_name: item for item in current_states}
                with connection.transaction():
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """UPDATE raw.import_run SET run_status = 'running',
                                      finished_at = NULL, error_summary = NULL
                                 WHERE run_id = %s""",
                            (run_id,),
                        )
                results = [
                    item for item in current_states if item.status in {"loaded", "skipped"}
                ]
            else:
                run_id = run_in_transaction(connection, lambda: _create_run(connection, report))
                by_name = {}

            for file_report in report.files:
                prior = by_name.get(file_report.file_name)
                if prior and not should_process_file(prior.status):
                    continue
                spec = SPEC_BY_FILE[file_report.file_name]
                try:
                    with ZipFile(report.archive_path, "r") as archive:
                        result = run_in_transaction(
                            connection,
                            lambda fr=file_report, source=archive: _copy_source_file(
                                connection, source, fr, run_id
                            ),
                        )
                    results.append(result)
                except Exception as exc:
                    # The file transaction has rolled back. Record failure in a new
                    # transaction so there can be no untracked partial RAW rows.
                    run_in_transaction(
                        connection,
                        lambda fr=file_report, error=exc: _record_file_failure(
                            connection, run_id, fr.file_name, fr.sha256,
                            fr.record_count, error,
                        ),
                    )
                    results.append(
                        FileLoadResult(file_report.file_name, "failed", file_report.record_count, 0)
                    )

            failed = any(item.status == "failed" for item in results)
            succeeded = not failed and len(results) == len(report.files)
            status = "succeeded" if succeeded else ("partial" if any(
                item.status in {"loaded", "skipped"} for item in results
            ) else "failed")
            loaded_total = sum(item.loaded_records for item in results)
            with connection.transaction():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """UPDATE raw.import_run
                              SET run_status = %s, source_record_count = %s,
                                  loaded_record_count = %s, finished_at = CURRENT_TIMESTAMP,
                                  error_summary = CASE WHEN %s = 'succeeded' THEN NULL
                                                       ELSE 'one_or_more_files_failed' END
                            WHERE run_id = %s""",
                        (
                            status,
                            sum(item.record_count for item in report.files),
                            loaded_total,
                            status,
                            run_id,
                        ),
                    )
            return LoadResult(status, run_id, False, tuple(results))
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s, 0))",
                    ("olist.raw.importer.v1",),
                )
