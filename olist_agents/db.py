"""Conexões com o PostgreSQL, separadas por finalidade (menor privilégio).

* `leitura()`  → olist_db com a role somente leitura; toda transação é READ ONLY e tem
  statement_timeout. Os agentes nunca recebem esta conexão nem escrevem SQL: só as
  ferramentas (olist_agents/tools) executam consultas fixas e parametrizadas.
* `registro()` → olist_ops com a role de runtime (casos, eventos, execuções).
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings

_pools: dict[str, ConnectionPool] = {}


@atexit.register
def fechar() -> None:
    for pool in _pools.values():
        pool.close(timeout=2)
    _pools.clear()


def _conninfo(dbname: str, user: str, password: str) -> str:
    return psycopg.conninfo.make_conninfo(
        host=settings.db_host, port=settings.db_port, dbname=dbname, user=user,
        password=password, connect_timeout=5, application_name="olist_agents",
    )


def _pool(name: str) -> ConnectionPool:
    if name not in _pools:
        if name == "leitura":
            info = _conninfo(settings.analytics_db, settings.analytics_user, settings.analytics_password)
        else:
            info = _conninfo(settings.ops_db, settings.ops_user, settings.ops_password)
        _pools[name] = ConnectionPool(info, min_size=1, max_size=12, open=True,
                                      kwargs={"row_factory": dict_row}, timeout=10)
    return _pools[name]


@contextmanager
def leitura(timeout_ms: int = 8000) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
    with _pool("leitura").connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
                yield cur


@contextmanager
def registro() -> Iterator[psycopg.Cursor[dict[str, Any]]]:
    with _pool("registro").connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                yield cur


def ping() -> dict[str, bool]:
    status = {}
    for name, ctx in (("historico", leitura), ("registro", registro)):
        try:
            with ctx() as cur:
                cur.execute("SELECT 1")
            status[name] = True
        except Exception:
            status[name] = False
    return status
