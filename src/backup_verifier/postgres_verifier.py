import gzip
import os
import shutil
import subprocess
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from loguru import logger
from psycopg import sql

from backup_verifier.config import TableExpectation
from backup_verifier.metrics import VerificationResult

SUPPORTED_SUFFIXES = (".dump", ".sql", ".sql.gz")


def get_pg_binary(name: str) -> str:
    """Finds the absolute path to a PostgreSQL client binary (psql or pg_restore)."""
    path = shutil.which(name)
    if path:
        return path
    for candidate in (
        f"/opt/homebrew/opt/libpq/bin/{name}",
        f"/opt/homebrew/bin/{name}",
    ):
        if Path(candidate).exists():
            return candidate
    return name


def find_latest_backup(backup_path: Path) -> Path | None:
    """Returns the newest PostgreSQL dump file from a file or directory path."""
    if not backup_path.exists():
        return None
    if backup_path.is_file():
        return backup_path

    candidates = [
        p
        for p in backup_path.iterdir()
        if p.is_file() and p.name.endswith(SUPPORTED_SUFFIXES)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _table_identifier(table_name: str) -> sql.Composable:
    """Builds a safely quoted SQL identifier for `table` or `schema.table`."""
    parts = [part.strip() for part in table_name.split(".")]
    if not parts or len(parts) > 2 or any(not part for part in parts):
        raise ValueError(f"Invalid table name: '{table_name}'")
    return sql.Identifier(*parts)


def _check_dump_integrity(backup_file: Path, env: dict[str, str]) -> bool:
    """Checks that the dump file is non-empty and structurally readable."""
    if backup_file.stat().st_size == 0:
        logger.error(f"FAILURE: Backup file '{backup_file}' is empty (0 bytes)!")
        return False

    name = backup_file.name
    if name.endswith(".dump"):
        pg_restore = get_pg_binary("pg_restore")
        result = subprocess.run(
            [pg_restore, "--list", str(backup_file)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        if not result.stdout.strip():
            logger.error(f"FAILURE: Archive '{backup_file}' has an empty table of contents!")
            return False
        return True

    if name.endswith(".sql.gz"):
        has_content = False
        with gzip.open(backup_file, "rt", encoding="utf-8") as gz_file:
            for line in gz_file:
                if line.strip():
                    has_content = True
                    break
        if not has_content:
            logger.error(f"FAILURE: Gzipped SQL dump '{backup_file}' contains no SQL statements!")
            return False
        return True

    if not backup_file.read_text(encoding="utf-8").strip():
        logger.error(f"FAILURE: SQL dump '{backup_file}' contains only whitespace!")
        return False
    return True


def _restore_dump(
    backup_file: Path,
    pg_host: str,
    pg_port: int,
    pg_user: str,
    sandbox_db: str,
    env: dict[str, str],
) -> None:
    """Restores a .dump, .sql, or .sql.gz backup into the ephemeral sandbox database."""
    name = backup_file.name
    if name.endswith(".dump"):
        pg_restore = get_pg_binary("pg_restore")
        subprocess.run(
            [
                pg_restore,
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                pg_user,
                "-d",
                sandbox_db,
                str(backup_file),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return

    psql = get_pg_binary("psql")
    base_cmd = [
        psql,
        "-v",
        "ON_ERROR_STOP=1",
        "-h",
        pg_host,
        "-p",
        str(pg_port),
        "-U",
        pg_user,
        "-d",
        sandbox_db,
    ]
    if name.endswith(".sql.gz"):
        with gzip.open(backup_file, "rb") as gz_file:
            sql_bytes = gz_file.read()
        subprocess.run(
            base_cmd,
            input=sql_bytes,
            env=env,
            capture_output=True,
            check=True,
        )
    else:
        subprocess.run(
            [*base_cmd, "-f", str(backup_file)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )


def _drop_sandbox_db(
    pg_host: str,
    pg_port: int,
    pg_user: str,
    password: str,
    pg_database: str,
    sandbox_db: str,
) -> None:
    """Drops the temporary sandbox database, ignoring cleanup errors."""
    try:
        with psycopg.connect(
            host=pg_host,
            port=pg_port,
            user=pg_user,
            password=password,
            dbname=pg_database,
            autocommit=True,
        ) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(sandbox_db)
                )
            )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to drop sandbox database '{sandbox_db}': {e}")


def verify_postgres(
    backup_path: str,
    password: str,
    expected_tables: list[TableExpectation],
    max_rpo_hours: int = 24,
    pg_host: str = "127.0.0.1",
    pg_port: int = 5432,
    pg_user: str = "postgres",
    pg_database: str = "postgres",
) -> VerificationResult:
    """
    Executes the 7-step PostgreSQL backup verification pipeline and returns status + RPO/RTO:
    1. Discover newest dump (.dump, .sql, .sql.gz)
    2. Check age (RPO)
    3. Verify file integrity (non-empty, valid archive/gzip/SQL)
    4. Restore into an ephemeral sandbox database
    5. Validate expected tables and minimum row counts via psycopg
    6. Measure restore time (RTO)
    7. Report status and drop the sandbox database
    """
    env = os.environ.copy()
    env["PGPASSWORD"] = password

    sandbox_db = f"bv_sandbox_{uuid.uuid4().hex[:8]}"
    sandbox_db_created = False
    age_hours: float | None = None
    restore_duration: float | None = None

    try:
        # Step 1: Discover newest dump file
        logger.info(f"Step 1: Discovering latest PostgreSQL dump in '{backup_path}'...")
        backup_file = find_latest_backup(Path(backup_path))
        if backup_file is None:
            logger.error(f"FAILURE: No PostgreSQL backup files found at '{backup_path}'!")
            return VerificationResult(success=False)

        mtime = datetime.fromtimestamp(backup_file.stat().st_mtime, tz=UTC)
        logger.info(f"Found latest backup '{backup_file.name}' from {mtime.isoformat()}")

        # Step 2: Check freshness (RPO)
        logger.info(f"Step 2: Checking backup age against RPO limit ({max_rpo_hours}h)...")
        age_hours = (datetime.now(UTC) - mtime).total_seconds() / 3600
        if age_hours > max_rpo_hours:
            logger.error(
                f"FAILURE: Latest backup is {age_hours:.2f} hours old, "
                f"exceeding max RPO of {max_rpo_hours} hours!"
            )
            return VerificationResult(success=False, rpo_hours=age_hours)
        logger.info(f"RPO check passed: backup is {age_hours:.2f} hours old.")

        # Step 3: Check dump file integrity
        logger.info("Step 3: Checking PostgreSQL dump integrity...")
        if not _check_dump_integrity(backup_file, env):
            return VerificationResult(success=False, rpo_hours=age_hours)

        # Step 4 & 6: Create ephemeral sandbox DB, restore dump, measure RTO
        logger.info(
            f"Step 4 & 6: Restoring '{backup_file.name}' into sandbox DB '{sandbox_db}' "
            f"on {pg_host}:{pg_port} and measuring RTO..."
        )
        with psycopg.connect(
            host=pg_host,
            port=pg_port,
            user=pg_user,
            password=password,
            dbname=pg_database,
            autocommit=True,
        ) as admin_conn:
            admin_conn.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(sandbox_db))
            )
            sandbox_db_created = True

        start_time = time.time()
        _restore_dump(
            backup_file=backup_file,
            pg_host=pg_host,
            pg_port=pg_port,
            pg_user=pg_user,
            sandbox_db=sandbox_db,
            env=env,
        )
        restore_duration = time.time() - start_time
        logger.info(f"Restore completed successfully in {restore_duration:.2f} seconds (RTO).")

        # Step 5: Validate real data (row counts)
        logger.info("Step 5: Validating expected table row counts...")
        all_tables_ok = True
        with psycopg.connect(
            host=pg_host,
            port=pg_port,
            user=pg_user,
            password=password,
            dbname=sandbox_db,
        ) as sandbox_conn:
            for expectation in expected_tables:
                table_ident = _table_identifier(expectation.table)
                query = sql.SQL("SELECT COUNT(*) FROM {}").format(table_ident)
                row = sandbox_conn.execute(query).fetchone()
                row_count = int(row[0]) if row is not None else 0
                if row_count < expectation.min_rows:
                    logger.error(
                        f"FAILURE: Table '{expectation.table}' has {row_count} rows, "
                        f"below minimum required ({expectation.min_rows})!"
                    )
                    all_tables_ok = False
                else:
                    logger.info(
                        f"SUCCESS: Table '{expectation.table}' has {row_count} rows "
                        f"(minimum required: {expectation.min_rows})."
                    )

        if not all_tables_ok:
            return VerificationResult(
                success=False, rpo_hours=age_hours, rto_seconds=restore_duration
            )

        # Step 7: Evaluate status -> OK
        logger.info("Step 7: Backup verification status: OK")
        return VerificationResult(success=True, rpo_hours=age_hours, rto_seconds=restore_duration)

    except subprocess.CalledProcessError as e:
        stderr = (
            e.stderr.decode("utf-8", errors="replace") if isinstance(e.stderr, bytes) else e.stderr
        )
        logger.error(f"PostgreSQL command failed: {e.cmd}\nOutput: {stderr}")
        return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Unexpected error during PostgreSQL verification: {e}")
        return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)
    finally:
        if sandbox_db_created:
            _drop_sandbox_db(
                pg_host=pg_host,
                pg_port=pg_port,
                pg_user=pg_user,
                password=password,
                pg_database=pg_database,
                sandbox_db=sandbox_db,
            )


def run_postgres_check(
    backup_path: str,
    password: str,
    expected_tables: list[TableExpectation],
    max_rpo_hours: int = 24,
    pg_host: str = "127.0.0.1",
    pg_port: int = 5432,
    pg_user: str = "postgres",
    pg_database: str = "postgres",
) -> bool:
    """Boolean wrapper around verify_postgres for callers that only need pass/fail."""
    return verify_postgres(
        backup_path=backup_path,
        password=password,
        expected_tables=expected_tables,
        max_rpo_hours=max_rpo_hours,
        pg_host=pg_host,
        pg_port=pg_port,
        pg_user=pg_user,
        pg_database=pg_database,
    ).success
