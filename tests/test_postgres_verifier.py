import gzip
import os
import subprocess
import time
from pathlib import Path
from typing import Self
from unittest.mock import MagicMock

import pytest

from backup_verifier.config import TableExpectation
from backup_verifier.postgres_verifier import find_latest_backup, run_postgres_check


class _FakeConn:
    """Minimal context-manager stand-in for psycopg.Connection."""

    def __init__(self, executed: list[str], row_counts: dict[str, int]) -> None:
        self._executed = executed
        self._row_counts = row_counts

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, query: object) -> MagicMock:
        rendered = query.as_string(None) if hasattr(query, "as_string") else str(query)
        self._executed.append(rendered)
        cursor = MagicMock()
        for table, count in self._row_counts.items():
            if f'"{table}"' in rendered:
                cursor.fetchone.return_value = (count,)
                return cursor
        cursor.fetchone.return_value = (0,)
        return cursor


def test_find_latest_backup_picks_newest_supported_file(tmp_path: Path) -> None:
    older = tmp_path / "db-old.sql"
    newer = tmp_path / "db-new.dump"
    ignored = tmp_path / "notes.txt"

    older.write_text("SELECT 1;")
    newer.write_bytes(b"PGDMP-data")
    ignored.write_text("ignore me")

    now = time.time()
    os.utime(older, (now - 3600, now - 3600))
    os.utime(newer, (now - 60, now - 60))
    os.utime(ignored, (now, now))

    assert find_latest_backup(tmp_path) == newer


def test_run_postgres_check_succeeds_for_sql_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dump = tmp_path / "app.sql"
    dump.write_text("CREATE TABLE orders (id INT); INSERT INTO orders VALUES (1), (2);")

    executed_queries: list[str] = []
    recorded_cmds: list[list[str]] = []

    def fake_connect(**_kwargs: object) -> _FakeConn:
        return _FakeConn(executed_queries, {"orders": 42, "users": 5})

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        recorded_cmds.append(cmd)
        return MagicMock(stdout="")

    monkeypatch.setattr("backup_verifier.postgres_verifier.psycopg.connect", fake_connect)
    monkeypatch.setattr("backup_verifier.postgres_verifier.subprocess.run", fake_run)
    monkeypatch.setattr("backup_verifier.postgres_verifier.get_pg_binary", lambda name: name)

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[
            TableExpectation(table="public.orders", min_rows=10),
            TableExpectation(table="users", min_rows=1),
        ],
    )

    assert ok is True
    assert len(recorded_cmds) == 1
    assert recorded_cmds[0][0] == "psql"
    assert any("CREATE DATABASE" in q for q in executed_queries)
    assert any("DROP DATABASE IF EXISTS" in q for q in executed_queries)


def test_run_postgres_check_succeeds_for_custom_dump_and_gzipped_sql(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Custom .dump file
    dump_file = tmp_path / "billing.dump"
    dump_file.write_bytes(b"PGDMP-fake-binary")

    executed_queries: list[str] = []
    recorded_cmds: list[list[str]] = []

    monkeypatch.setattr(
        "backup_verifier.postgres_verifier.psycopg.connect",
        lambda **_kwargs: _FakeConn(executed_queries, {"invoices": 3}),
    )

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        recorded_cmds.append(cmd)
        if "--list" in cmd:
            return MagicMock(stdout="1; 1259 TABLE public invoices")
        return MagicMock(stdout="")

    monkeypatch.setattr("backup_verifier.postgres_verifier.subprocess.run", fake_run)
    monkeypatch.setattr("backup_verifier.postgres_verifier.get_pg_binary", lambda name: name)

    ok_dump = run_postgres_check(
        backup_path=str(dump_file),
        password="secret",
        expected_tables=[TableExpectation(table="invoices", min_rows=1)],
    )
    assert ok_dump is True
    assert any("--list" in cmd for cmd in recorded_cmds)
    assert any("--exit-on-error" in cmd for cmd in recorded_cmds)

    # 2. Gzipped .sql.gz file
    gz_file = tmp_path / "billing.sql.gz"
    with gzip.open(gz_file, "wt", encoding="utf-8") as f:
        f.write("CREATE TABLE invoices (id INT);")

    recorded_cmds.clear()
    ok_gz = run_postgres_check(
        backup_path=str(gz_file),
        password="secret",
        expected_tables=[TableExpectation(table="invoices", min_rows=1)],
    )
    assert ok_gz is True
    assert recorded_cmds[0][0] == "psql"


def test_run_postgres_check_fails_when_no_backups_found(tmp_path: Path) -> None:
    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
    )
    assert ok is False


def test_run_postgres_check_fails_when_rpo_exceeded(tmp_path: Path) -> None:
    stale = tmp_path / "stale.sql"
    stale.write_text("SELECT 1;")
    old_ts = time.time() - (30 * 3600)
    os.utime(stale, (old_ts, old_ts))

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
        max_rpo_hours=24,
    )
    assert ok is False


def test_run_postgres_check_fails_on_zero_byte_dump(tmp_path: Path) -> None:
    empty = tmp_path / "empty.sql"
    empty.write_text("")

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
    )
    assert ok is False


def test_run_postgres_check_fails_on_corrupt_gzip(tmp_path: Path) -> None:
    corrupt = tmp_path / "broken.sql.gz"
    corrupt.write_bytes(b"not-valid-gzip-bytes")

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
    )
    assert ok is False


def test_run_postgres_check_fails_when_row_count_below_minimum_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dump = tmp_path / "empty_table.sql"
    dump.write_text("CREATE TABLE orders (id INT);")

    executed_queries: list[str] = []
    monkeypatch.setattr(
        "backup_verifier.postgres_verifier.psycopg.connect",
        lambda **_kwargs: _FakeConn(executed_queries, {"orders": 0}),
    )
    monkeypatch.setattr(
        "backup_verifier.postgres_verifier.subprocess.run",
        lambda *_args, **_kwargs: MagicMock(stdout=""),
    )
    monkeypatch.setattr("backup_verifier.postgres_verifier.get_pg_binary", lambda name: name)

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
    )

    assert ok is False
    assert any("DROP DATABASE IF EXISTS" in q for q in executed_queries)


def test_run_postgres_check_fails_on_restore_error_and_still_drops_sandbox_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dump = tmp_path / "broken.sql"
    dump.write_text("INVALID SQL SYNTAX;")

    executed_queries: list[str] = []
    monkeypatch.setattr(
        "backup_verifier.postgres_verifier.psycopg.connect",
        lambda **_kwargs: _FakeConn(executed_queries, {}),
    )

    def fail_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        raise subprocess.CalledProcessError(returncode=3, cmd=cmd, stderr="syntax error")

    monkeypatch.setattr("backup_verifier.postgres_verifier.subprocess.run", fail_run)
    monkeypatch.setattr("backup_verifier.postgres_verifier.get_pg_binary", lambda name: name)

    ok = run_postgres_check(
        backup_path=str(tmp_path),
        password="secret",
        expected_tables=[TableExpectation(table="orders", min_rows=1)],
    )

    assert ok is False
    assert any("DROP DATABASE IF EXISTS" in q for q in executed_queries)
