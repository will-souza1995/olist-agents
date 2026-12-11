"""Command-line entry point; dry-run is the default and never connects to DB."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .archive import ArchiveValidationError, inspect_archive
from .config import ConfigurationError, load_database_settings
from .loader import ImportSafetyError, load_archive


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Valida o ZIP original da Olist ou, com --load, importa para RAW."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true",
        help="valida ZIP/CSV e mostra contagens e checksums (padrão).",
    )
    mode.add_argument(
        "--load", action="store_true",
        help="executa a carga auditada em raw; requer autorização explícita.",
    )
    parser.add_argument(
        "--archive", type=Path, default=Path("data/raw/archive.zip"),
        help="caminho do ZIP original (padrão: data/raw/archive.zip).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = inspect_archive(args.archive)
        print("mode=" + ("load" if args.load else "dry-run"))
        print("archive=" + report.archive_name)
        print("archive_sha256=" + report.archive_sha256)
        print("csv_count=" + str(len(report.files)))
        print("records_exclude_header=True")
        for item in report.files:
            print(
                f"file={item.file_name} table=raw.{item.table_name} "
                f"columns={len(item.headers)} records={item.record_count} "
                f"bytes={item.uncompressed_size_bytes} sha256={item.sha256}"
            )

        if not args.load:
            print("dry_run=PASS; database_not_accessed=True")
            return 0

        settings = load_database_settings()
        result = load_archive(report, settings)
        print(
            f"load_status={result.status} run_id={result.run_id} "
            f"already_succeeded={result.already_succeeded}"
        )
        for item in result.files:
            print(
                f"file_status={item.status} file={item.file_name} "
                f"source_records={item.source_records} loaded_records={item.loaded_records}"
            )
        return 0 if result.status == "succeeded" else 1
    except (ArchiveValidationError, ConfigurationError, ImportSafetyError) as exc:
        print(f"Falha segura [{type(exc).__name__}]: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # Do not print driver messages; they may include connection metadata.
        print(
            f"Falha técnica [{type(exc).__name__}]. "
            "Detalhes de linha/credenciais foram omitidos.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
