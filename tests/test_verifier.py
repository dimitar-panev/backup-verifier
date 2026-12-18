import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backup_verifier.verifier import parse_restic_time, run_restic_check


def test_parse_restic_time_truncates_nanoseconds() -> None:
    parsed = parse_restic_time("2026-12-16T00:09:49.604639612+02:00")

    assert parsed.year == 2026
    assert parsed.month == 12
    assert parsed.day == 16
    assert parsed.microsecond == 604639
    assert parsed.tzinfo is not None


def test_run_restic_check_succeeds_and_uses_no_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sandbox = tmp_path / "sandbox"
    expected_file = "app-data/system-state/verification-key.txt"
    recent_time = datetime.now(UTC).isoformat()
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        recorded_cmds.append(cmd)
        if "snapshots" in cmd:
            return MagicMock(stdout=json.dumps([{"id": "abcdef123456", "time": recent_time}]))
        if "restore" in cmd:
            target = sandbox / expected_file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("valid-backup-data")
        return MagicMock(stdout="")

    monkeypatch.setattr("backup_verifier.verifier.get_restic_path", lambda: "restic")
    monkeypatch.setattr("backup_verifier.verifier.subprocess.run", fake_run)

    ok = run_restic_check(
        repo_path="/repo",
        password="secret",
        expected_file=expected_file,
        sandbox_path=sandbox,
        max_rpo_hours=24,
    )

    assert ok is True
    assert len(recorded_cmds) == 3
    for cmd in recorded_cmds:
        assert "--no-cache" in cmd
        assert "--no-lock" in cmd


def test_run_restic_check_fails_when_no_snapshots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backup_verifier.verifier.get_restic_path", lambda: "restic")
    monkeypatch.setattr(
        "backup_verifier.verifier.subprocess.run",
        lambda *_args, **_kwargs: MagicMock(stdout="[]"),
    )

    ok = run_restic_check(
        repo_path="/repo",
        password="secret",
        expected_file="key.txt",
        sandbox_path=tmp_path / "sandbox",
    )

    assert ok is False


def test_run_restic_check_fails_when_rpo_exceeded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale_time = (datetime.now(UTC) - timedelta(hours=30)).isoformat()
    call_count = 0

    def fake_run(*_args: object, **_kwargs: object) -> MagicMock:
        nonlocal call_count
        call_count += 1
        return MagicMock(stdout=json.dumps([{"id": "abcdef123456", "time": stale_time}]))

    monkeypatch.setattr("backup_verifier.verifier.get_restic_path", lambda: "restic")
    monkeypatch.setattr("backup_verifier.verifier.subprocess.run", fake_run)

    ok = run_restic_check(
        repo_path="/repo",
        password="secret",
        expected_file="key.txt",
        sandbox_path=tmp_path / "sandbox",
        max_rpo_hours=24,
    )

    assert ok is False
    assert call_count == 1


@pytest.mark.parametrize(
    "file_content",
    [
        None,  # file missing
        "",  # 0 bytes
        "   \n\t  ",  # whitespace only
    ],
)
def test_run_restic_check_fails_on_invalid_restored_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    file_content: str | None,
) -> None:
    sandbox = tmp_path / "sandbox"
    expected_file = "key.txt"
    recent_time = datetime.now(UTC).isoformat()

    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        if "snapshots" in cmd:
            return MagicMock(stdout=json.dumps([{"id": "abcdef123456", "time": recent_time}]))
        if "restore" in cmd and file_content is not None:
            target = sandbox / expected_file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(file_content)
        return MagicMock(stdout="")

    monkeypatch.setattr("backup_verifier.verifier.get_restic_path", lambda: "restic")
    monkeypatch.setattr("backup_verifier.verifier.subprocess.run", fake_run)

    ok = run_restic_check(
        repo_path="/repo",
        password="secret",
        expected_file=expected_file,
        sandbox_path=sandbox,
    )

    assert ok is False


def test_run_restic_check_fails_on_subprocess_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(cmd: list[str], **_kwargs: object) -> MagicMock:
        raise subprocess.CalledProcessError(returncode=1, cmd=cmd, stderr="repo error")

    monkeypatch.setattr("backup_verifier.verifier.get_restic_path", lambda: "restic")
    monkeypatch.setattr("backup_verifier.verifier.subprocess.run", fake_run)

    ok = run_restic_check(
        repo_path="/repo",
        password="secret",
        expected_file="key.txt",
        sandbox_path=tmp_path / "sandbox",
    )

    assert ok is False
