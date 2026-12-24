from pathlib import Path

import pytest
from typer.testing import CliRunner

from backup_verifier.cli import app

runner = CliRunner()


def _write_restic_config(tmp_path: Path) -> Path:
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
    return config_path


def _write_postgres_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        """
version: "1.0"
targets:
  - name: billing_db
    type: postgres
    backup_path: /backups/postgres
    password_env: PG_SANDBOX_PASSWORD
    max_rpo_hours: 24
    expected_tables:
      - table: orders
        min_rows: 5
""".strip()
    )
    return config_path


def test_cli_exits_zero_when_restic_target_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_restic_config(tmp_path)
    monkeypatch.setenv("RESTIC_PASSWORD_PORTAL", "secret")
    monkeypatch.setattr("backup_verifier.cli.run_restic_check", lambda **_kwargs: True)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 0


def test_cli_exits_zero_when_postgres_target_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_postgres_config(tmp_path)
    monkeypatch.setenv("PG_SANDBOX_PASSWORD", "pg-secret")
    called: dict[str, object] = {}

    def fake_pg_check(**kwargs: object) -> bool:
        called.update(kwargs)
        return True

    monkeypatch.setattr("backup_verifier.cli.run_postgres_check", fake_pg_check)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 0
    assert called["backup_path"] == "/backups/postgres"
    assert called["password"] == "pg-secret"


def test_cli_exits_one_when_postgres_target_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_postgres_config(tmp_path)
    monkeypatch.setenv("PG_SANDBOX_PASSWORD", "pg-secret")
    monkeypatch.setattr("backup_verifier.cli.run_postgres_check", lambda **_kwargs: False)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 1


def test_cli_exits_one_when_password_env_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_restic_config(tmp_path)
    monkeypatch.delenv("RESTIC_PASSWORD_PORTAL", raising=False)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 1


def test_cli_exits_one_when_config_missing(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["--config", str(tmp_path / "missing.yaml")],
    )

    assert result.exit_code == 1
