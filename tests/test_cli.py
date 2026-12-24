from pathlib import Path

import pytest
from typer.testing import CliRunner

from backup_verifier.cli import app
from backup_verifier.metrics import VerificationResult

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
    monkeypatch.setattr(
        "backup_verifier.cli.verify_restic",
        lambda **_kwargs: VerificationResult(success=True, rpo_hours=1.0, rto_seconds=0.5),
    )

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

    def fake_pg_verify(**kwargs: object) -> VerificationResult:
        called.update(kwargs)
        return VerificationResult(success=True, rpo_hours=2.0, rto_seconds=1.1)

    monkeypatch.setattr("backup_verifier.cli.verify_postgres", fake_pg_verify)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 0
    assert called["backup_path"] == "/backups/postgres"
    assert called["password"] == "pg-secret"


def test_cli_pushes_metrics_when_pushgateway_url_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_restic_config(tmp_path)
    monkeypatch.setenv("RESTIC_PASSWORD_PORTAL", "secret")
    monkeypatch.setattr(
        "backup_verifier.cli.verify_restic",
        lambda **_kwargs: VerificationResult(success=True, rpo_hours=0.5, rto_seconds=0.3),
    )
    pushed: list[dict[str, object]] = []
    monkeypatch.setattr(
        "backup_verifier.cli.push_verification_metrics",
        lambda **kwargs: pushed.append(kwargs) or True,
    )

    result = runner.invoke(
        app,
        [
            "--config",
            str(config_path),
            "--sandbox",
            str(tmp_path / "sandbox"),
            "--pushgateway-url",
            "http://pushgateway:9091",
        ],
    )

    assert result.exit_code == 0
    assert len(pushed) == 1
    assert pushed[0]["pushgateway_url"] == "http://pushgateway:9091"
    assert pushed[0]["target_name"] == "portal"
    assert pushed[0]["target_type"] == "restic"


def test_cli_exits_one_when_postgres_target_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_postgres_config(tmp_path)
    monkeypatch.setenv("PG_SANDBOX_PASSWORD", "pg-secret")
    monkeypatch.setattr(
        "backup_verifier.cli.verify_postgres",
        lambda **_kwargs: VerificationResult(success=False),
    )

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
