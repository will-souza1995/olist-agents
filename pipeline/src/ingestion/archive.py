"""Read and validate Olist CSV members without extracting the ZIP."""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterator, TextIO
from zipfile import BadZipFile, ZipFile

from .manifest import CSV_SPECS, TableSpec


class ArchiveValidationError(ValueError):
    """A safe-to-display archive or CSV structure error."""


@dataclass(frozen=True)
class ArchiveFileReport:
    file_name: str
    member_name: str
    table_name: str
    headers: tuple[str, ...]
    record_count: int
    sha256: str
    uncompressed_size_bytes: int


@dataclass(frozen=True)
class ArchiveReport:
    archive_name: str
    archive_path: Path
    archive_sha256: str
    files: tuple[ArchiveFileReport, ...]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _member_sha256(archive: ZipFile, member_name: str) -> str:
    digest = hashlib.sha256()
    with archive.open(member_name, "r") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_csv(
    stream: TextIO,
    spec: TableSpec,
) -> tuple[tuple[str, ...], Iterator[tuple[int, tuple[str, ...]]]]:
    """Validate the exact header and yield numbered logical CSV records."""
    reader = csv.reader(
        stream,
        delimiter=",",
        quotechar='"',
        doublequote=True,
        strict=True,
    )
    try:
        headers = tuple(next(reader))
    except StopIteration as exc:
        raise ArchiveValidationError(f"{spec.file_name}: CSV sem cabeçalho.") from exc
    except csv.Error as exc:
        raise ArchiveValidationError(f"{spec.file_name}: cabeçalho CSV inválido.") from exc
    except UnicodeDecodeError as exc:
        raise ArchiveValidationError(
            f"{spec.file_name}: conteúdo não está em UTF-8 válido."
        ) from exc

    if headers != spec.columns:
        raise ArchiveValidationError(
            f"{spec.file_name}: cabeçalho ou ordem de colunas difere do mapeamento RAW."
        )

    def records() -> Iterator[tuple[int, tuple[str, ...]]]:
        try:
            for logical_number, row in enumerate(reader, start=1):
                if len(row) != len(headers):
                    raise ArchiveValidationError(
                        f"{spec.file_name}: registro lógico {logical_number} tem "
                        f"{len(row)} campos; esperado {len(headers)}."
                    )
                if any("\x00" in value for value in row):
                    raise ArchiveValidationError(
                        f"{spec.file_name}: registro lógico {logical_number} contém "
                        "caractere NUL, não armazenável em PostgreSQL TEXT."
                    )
                yield logical_number, tuple(row)
        except csv.Error as exc:
            raise ArchiveValidationError(
                f"{spec.file_name}: erro de sintaxe no CSV após o registro lógico "
                f"{reader.line_num}."
            ) from exc
        except UnicodeDecodeError as exc:
            raise ArchiveValidationError(
                f"{spec.file_name}: conteúdo não está em UTF-8 válido."
            ) from exc

    return headers, records()


def inspect_archive(
    archive_path: Path,
    specs: tuple[TableSpec, ...] = CSV_SPECS,
) -> ArchiveReport:
    """Validate all expected CSVs and calculate logical counts and checksums."""
    archive_path = archive_path.resolve()
    if not archive_path.is_file():
        raise ArchiveValidationError("Arquivo ZIP não encontrado no caminho informado.")

    try:
        archive_checksum = sha256_file(archive_path)
        with ZipFile(archive_path, "r") as archive:
            csv_members: dict[str, str] = {}
            for member_name in archive.namelist():
                base_name = PurePosixPath(member_name).name
                if not base_name.lower().endswith(".csv"):
                    continue
                if base_name in csv_members:
                    raise ArchiveValidationError(
                        f"ZIP contém mais de um CSV com o nome {base_name}."
                    )
                csv_members[base_name] = member_name

            expected_names = {spec.file_name for spec in specs}
            actual_names = set(csv_members)
            missing = sorted(expected_names - actual_names)
            unexpected = sorted(actual_names - expected_names)
            if missing:
                raise ArchiveValidationError(
                    "ZIP não contém todos os CSVs obrigatórios: " + ", ".join(missing)
                )
            if unexpected:
                raise ArchiveValidationError(
                    "ZIP contém CSVs fora do mapeamento esperado: " + ", ".join(unexpected)
                )

            reports: list[ArchiveFileReport] = []
            for spec in specs:
                member_name = csv_members[spec.file_name]
                checksum = _member_sha256(archive, member_name)
                info = archive.getinfo(member_name)
                count = 0
                with archive.open(member_name, "r") as binary:
                    import io

                    with io.TextIOWrapper(
                        binary, encoding="utf-8-sig", newline=""
                    ) as text:
                        headers, rows = parse_csv(text, spec)
                        for _logical_number, _row in rows:
                            count += 1
                reports.append(
                    ArchiveFileReport(
                        file_name=spec.file_name,
                        member_name=member_name,
                        table_name=spec.table_name,
                        headers=headers,
                        record_count=count,
                        sha256=checksum,
                        uncompressed_size_bytes=info.file_size,
                    )
                )
    except BadZipFile as exc:
        raise ArchiveValidationError("O arquivo informado não é um ZIP válido.") from exc
    except (OSError, RuntimeError) as exc:
        raise ArchiveValidationError(
            "Não foi possível ler o ZIP ou um de seus membros."
        ) from exc

    return ArchiveReport(
        archive_name=archive_path.name,
        archive_path=archive_path,
        archive_sha256=archive_checksum,
        files=tuple(reports),
    )
