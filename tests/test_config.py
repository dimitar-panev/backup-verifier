from pathlib import Path

import pytest
from pydantic import ValidationError

from backup_verifier.config import load_config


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

    assert settings.targets[0].name == "portal"
    assert settings.targets[0].max_rpo_hours == 24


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
