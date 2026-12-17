from pathlib import Path

import pytest
from typer.testing import CliRunner

from backup_verifier.cli import app

runner = CliRunner()


def _write_config(tmp_path: Path, target_type: str = "restic") -> Path:
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(
        f"""
version: "1.0"
targets:
  - name: portal
    type: {target_type}
    repo_path: /backups/portal
    password_env: RESTIC_PASSWORD_PORTAL
    max_rpo_hours: 24
    expected_file: app-data/verification-key.txt
""".strip()
    )
    return config_path


def test_cli_exits_zero_when_restic_target_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_config(tmp_path, target_type="restic")
    monkeypatch.setenv("RESTIC_PASSWORD_PORTAL", "secret")
    monkeypatch.setattr("backup_verifier.cli.run_restic_check", lambda **_kwargs: True)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 0


def test_cli_exits_one_when_password_env_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_config(tmp_path, target_type="restic")
    monkeypatch.delenv("RESTIC_PASSWORD_PORTAL", raising=False)

    result = runner.invoke(
        app,
        ["--config", str(config_path), "--sandbox", str(tmp_path / "sandbox")],
    )

    assert result.exit_code == 1


def test_cli_exits_one_when_target_type_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _write_config(tmp_path, target_type="postgres")
    monkeypatch.setenv("RESTIC_PASSWORD_PORTAL", "secret")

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
