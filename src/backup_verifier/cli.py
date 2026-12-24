import os
from pathlib import Path

import typer
from loguru import logger

from backup_verifier.config import PostgresTarget, ResticTarget, load_config
from backup_verifier.postgres_verifier import run_postgres_check
from backup_verifier.verifier import run_restic_check

app = typer.Typer(help="Automated nightly backup verification tool")


@app.command()
def run(
    config: Path = typer.Option(  # noqa: B008
        "targets.yaml",
        "--config",
        "-c",
        help="Path to the YAML configuration file",
    ),
    sandbox: Path = typer.Option(  # noqa: B008
        "sandbox-restore",
        "--sandbox",
        "-s",
        help="Path to the temporary sandbox restore folder",
    ),
):
    """Runs the backup verification pipeline for all targets in the config."""
    logger.info(f"Loading configuration from {config}...")
    try:
        settings = load_config(config)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to load configuration: {e}")
        raise typer.Exit(code=1)

    success_all = True
    for target in settings.targets:
        logger.info(f"--- Verifying target: {target.name} (type: {target.type}) ---")

        password = os.environ.get(target.password_env)
        if not password:
            logger.error(f"Environment variable '{target.password_env}' is not set!")
            success_all = False
            continue

        if isinstance(target, ResticTarget):
            success = run_restic_check(
                repo_path=target.repo_path,
                password=password,
                expected_file=target.expected_file,
                sandbox_path=sandbox,
                max_rpo_hours=target.max_rpo_hours,
            )
            if not success:
                success_all = False
        elif isinstance(target, PostgresTarget):
            success = run_postgres_check(
                backup_path=target.backup_path,
                password=password,
                expected_tables=target.expected_tables,
                max_rpo_hours=target.max_rpo_hours,
                pg_host=target.pg_host,
                pg_port=target.pg_port,
                pg_user=target.pg_user,
                pg_database=target.pg_database,
            )
            if not success:
                success_all = False
        else:
            logger.error(f"Target type '{target.type}' is not supported yet.")
            success_all = False

    if not success_all:
        logger.error("Some backup verifications FAILED.")
        raise typer.Exit(code=1)

    logger.info("All backup verifications passed successfully!")


if __name__ == "__main__":
    app()
