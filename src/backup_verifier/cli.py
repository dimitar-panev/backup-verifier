import os
from pathlib import Path

import typer
from loguru import logger

from backup_verifier.config import PostgresTarget, ResticTarget, load_config
from backup_verifier.metrics import VerificationResult, push_verification_metrics
from backup_verifier.postgres_verifier import verify_postgres
from backup_verifier.verifier import verify_restic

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
    pushgateway_url: str | None = typer.Option(
        None,
        "--pushgateway-url",
        envvar="PUSHGATEWAY_URL",
        help="Optional Prometheus Pushgateway URL for exporting verification metrics",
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
            result = VerificationResult(success=False)
        elif isinstance(target, ResticTarget):
            result = verify_restic(
                repo_path=target.repo_path,
                password=password,
                expected_file=target.expected_file,
                sandbox_path=sandbox,
                max_rpo_hours=target.max_rpo_hours,
            )
        elif isinstance(target, PostgresTarget):
            result = verify_postgres(
                backup_path=target.backup_path,
                password=password,
                expected_tables=target.expected_tables,
                max_rpo_hours=target.max_rpo_hours,
                pg_host=target.pg_host,
                pg_port=target.pg_port,
                pg_user=target.pg_user,
                pg_database=target.pg_database,
            )
        else:
            logger.error(f"Target type '{target.type}' is not supported yet.")
            result = VerificationResult(success=False)

        if pushgateway_url:
            push_verification_metrics(
                pushgateway_url=pushgateway_url,
                target_name=target.name,
                target_type=target.type,
                result=result,
            )

        if not result.success:
            success_all = False

    if not success_all:
        logger.error("Some backup verifications FAILED.")
        raise typer.Exit(code=1)

    logger.info("All backup verifications passed successfully!")


if __name__ == "__main__":
    app()
