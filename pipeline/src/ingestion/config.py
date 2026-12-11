"""Small, dependency-free loader for this project's local .env values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ConfigurationError(ValueError):
    """Missing or invalid connection settings, without exposing secret values."""


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    dbname: str
    user: str
    password: str

    def connection_kwargs(self) -> dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            "user": self.user,
            "password": self.password,
            "application_name": "olist_raw_importer",
        }


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ConfigurationError("Não foi possível ler o arquivo .env.") from exc

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[7:].lstrip()
        key, separator, value = stripped.partition("=")
        if not separator or not key.strip():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_database_settings(env_path: Path = Path(".env")) -> DatabaseSettings:
    """Read required PostgreSQL settings without logging any values."""
    file_values = _read_env_file(env_path)

    def setting(name: str, default: str | None = None) -> str | None:
        return os.environ.get(name, file_values.get(name, default))

    missing = [
        name for name in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
        if not setting(name)
    ]
    if missing:
        raise ConfigurationError(
            "Variáveis necessárias ausentes ou vazias: " + ", ".join(missing)
        )

    raw_port = setting("POSTGRES_PORT", "5432")
    try:
        port = int(raw_port or "5432")
    except ValueError as exc:
        raise ConfigurationError("POSTGRES_PORT deve ser um número inteiro.") from exc
    if not 1 <= port <= 65535:
        raise ConfigurationError("POSTGRES_PORT fora do intervalo permitido.")

    database_name = setting("POSTGRES_DB") or ""
    if database_name != "olist_db":
        raise ConfigurationError("O importador RAW só pode acessar o banco aprovado olist_db.")

    host = (setting("POSTGRES_HOST", "127.0.0.1") or "127.0.0.1").strip()
    if host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise ConfigurationError(
            "POSTGRES_HOST deve apontar para loopback: 127.0.0.1, localhost ou ::1."
        )

    return DatabaseSettings(
        host=host,
        port=port,
        dbname=database_name,
        user=setting("POSTGRES_USER") or "",
        password=setting("POSTGRES_PASSWORD") or "",
    )
