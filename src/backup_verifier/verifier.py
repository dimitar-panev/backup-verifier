import json
import os
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from loguru import logger

from backup_verifier.metrics import VerificationResult


def get_restic_path() -> str:
    """Finds the absolute path to the restic binary."""
    path = shutil.which("restic")
    if path:
        return path
    brew_path = "/opt/homebrew/bin/restic"
    if Path(brew_path).exists():
        return brew_path
    return "restic"


def parse_restic_time(timestamp: str) -> datetime:
    """Parses restic RFC3339Nano timestamps into a timezone-aware datetime."""
    # Python's fromisoformat supports up to 6 fractional digits (microseconds),
    # whereas restic (Go) can output up to 9 digits (nanoseconds).
    normalized = re.sub(r"(\.\d{6})\d+", r"\1", timestamp)
    return datetime.fromisoformat(normalized)


def verify_restic(
    repo_path: str,
    password: str,
    expected_file: str,
    sandbox_path: Path,
    max_rpo_hours: int = 24,
) -> VerificationResult:
    """
    Executes the 7-step restic verification process and returns status + RPO/RTO metrics:
    1. Find newest backup
    2. Check age (RPO)
    3. Check file integrity
    4. Restore to sandbox
    5. Verify real data exists (and is not empty)
    6. Measure restore time (RTO)
    7. Evaluate status
    """
    env = os.environ.copy()
    env["RESTIC_PASSWORD"] = password
    env["RESTIC_REPOSITORY"] = repo_path

    restic_bin = get_restic_path()
    age_hours: float | None = None
    restore_duration: float | None = None

    try:
        # Step 1: List snapshots to find the newest
        logger.info(f"Step 1: Checking restic snapshots using {restic_bin}...")
        result = subprocess.run(
            [restic_bin, "--no-cache", "--no-lock", "snapshots", "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        snapshots = json.loads(result.stdout)
        if not snapshots:
            logger.error("FAILURE: No snapshots found in repository!")
            return VerificationResult(success=False)

        newest_snapshot = snapshots[-1]
        snapshot_id = newest_snapshot["id"][:8]
        snapshot_time_str = newest_snapshot["time"]
        logger.info(f"Found latest snapshot ID: {snapshot_id} from {snapshot_time_str}")

        # Step 2: Check age (RPO)
        logger.info(f"Step 2: Checking backup age against RPO limit ({max_rpo_hours}h)...")
        snapshot_time = parse_restic_time(snapshot_time_str)
        age_hours = (datetime.now(UTC) - snapshot_time.astimezone(UTC)).total_seconds() / 3600
        if age_hours > max_rpo_hours:
            logger.error(
                f"FAILURE: Latest snapshot is {age_hours:.2f} hours old, "
                f"exceeding max RPO of {max_rpo_hours} hours!"
            )
            return VerificationResult(success=False, rpo_hours=age_hours)
        logger.info(f"RPO check passed: backup is {age_hours:.2f} hours old.")

        # Step 3: Check file integrity of the backup
        logger.info("Step 3: Checking restic repository integrity...")
        subprocess.run(
            [restic_bin, "--no-cache", "--no-lock", "check"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

        # Step 4 & 6: Restore to sandbox and measure restore time (RTO)
        logger.info("Step 4 & 6: Restoring latest snapshot to sandbox and measuring RTO...")
        if sandbox_path.exists():
            for item in sandbox_path.iterdir():
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
        else:
            sandbox_path.mkdir(parents=True, exist_ok=True)

        start_time = time.time()
        subprocess.run(
            [restic_bin, "--no-cache", "--no-lock", "restore", "latest", "--target", str(sandbox_path)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        restore_duration = time.time() - start_time
        logger.info(f"Restore completed successfully in {restore_duration:.2f} seconds (RTO).")

        # Step 5: Look inside sandbox to verify the real data exists and is non-empty
        logger.info("Step 5: Verifying expected file exists and is non-empty...")
        target_file = sandbox_path / expected_file
        if not target_file.exists():
            logger.error(f"FAILURE: Expected file '{expected_file}' not found in sandbox at {target_file}!")
            return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)

        if target_file.stat().st_size == 0:
            logger.error(f"FAILURE: Expected file '{expected_file}' is empty (0 bytes)!")
            return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)

        content = target_file.read_text().strip()
        if not content:
            logger.error(f"FAILURE: Expected file '{expected_file}' contains only whitespace!")
            return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)

        logger.info(f"SUCCESS: Found expected file '{expected_file}' with content: '{content}'")

        # Step 7: Evaluate status -> OK
        logger.info("Step 7: Backup verification status: OK")
        return VerificationResult(success=True, rpo_hours=age_hours, rto_seconds=restore_duration)

    except subprocess.CalledProcessError as e:
        logger.error(f"Command failed: {e.cmd}\nOutput: {e.stderr}")
        return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Unexpected error during verification: {e}")
        return VerificationResult(success=False, rpo_hours=age_hours, rto_seconds=restore_duration)


def run_restic_check(
    repo_path: str,
    password: str,
    expected_file: str,
    sandbox_path: Path,
    max_rpo_hours: int = 24,
) -> bool:
    """Boolean wrapper around verify_restic for callers that only need pass/fail."""
    return verify_restic(
        repo_path=repo_path,
        password=password,
        expected_file=expected_file,
        sandbox_path=sandbox_path,
        max_rpo_hours=max_rpo_hours,
    ).success
