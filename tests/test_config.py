from pathlib import Path

import pytest
from pydantic import ValidationError

from backup_verifier.config import PostgresTarget, ResticTarget, load_config


def test_load_config_reads_restic_target(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        """
version: "1.0"
targets:
  - name: portal
    type: restic
    repo_path: /backups/portal
    password_env: RESTIC_PASSWORD_PORTAL
    max_rpo_hours: 24
    expected_file: app-data/verification-key.txt
""".strip()
    )

    settings = load_config(config_path)

    assert isinstance(settings.targets[0], ResticTarget)
    assert settings.targets[0].name == "portal"
    assert settings.targets[0].max_rpo_hours == 24


def test_load_config_reads_postgres_target(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        """
version: "1.0"
targets:
  - name: billing_db
    type: postgres
    backup_path: /mnt/vault/postgres
    password_env: PG_SANDBOX_PASSWORD
    max_rpo_hours: 12
    expected_tables:
      - table: public.invoices
        min_rows: 10
      - table: customers
""".strip()
    )

    settings = load_config(config_path)

    target = settings.targets[0]
    assert isinstance(target, PostgresTarget)
    assert target.name == "billing_db"
    assert target.pg_host == "127.0.0.1"
    assert target.pg_port == 5432
    assert len(target.expected_tables) == 2
    assert target.expected_tables[0].table == "public.invoices"
    assert target.expected_tables[0].min_rows == 10
    assert target.expected_tables[1].min_rows == 1


def test_load_config_rejects_postgres_target_without_expected_tables(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        """
version: "1.0"
targets:
  - name: billing_db
    type: postgres
    backup_path: /mnt/vault/postgres
    password_env: PG_SANDBOX_PASSWORD
    expected_tables: []
""".strip()
    )

    with pytest.raises(ValidationError):
        load_config(config_path)


def test_load_config_rejects_unknown_target_type(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        """
version: "1.0"
targets:
  - name: portal
    type: mysql
    repo_path: /backups/portal
    password_env: RESTIC_PASSWORD_PORTAL
    expected_file: app-data/verification-key.txt
""".strip()
    )

    with pytest.raises(ValidationError):
        load_config(config_path)
