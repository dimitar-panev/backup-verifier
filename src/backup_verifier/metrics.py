import time
from dataclasses import dataclass

from loguru import logger
from prometheus_client import CollectorRegistry, Gauge, pushadd_to_gateway


@dataclass(slots=True)
class VerificationResult:
    """Outcome and measured RPO/RTO metrics from a single target verification."""

    success: bool
    rpo_hours: float | None = None
    rto_seconds: float | None = None


def push_verification_metrics(
    pushgateway_url: str,
    target_name: str,
    target_type: str,
    result: VerificationResult,
    job_name: str = "backup_verifier",
) -> bool:
    """
    Pushes backup verification metrics for a target to Prometheus Pushgateway.

    Uses `pushadd_to_gateway` (HTTP POST) so that on a failed run,
    `backup_verification_last_success_timestamp_seconds` from the previous
    successful run is preserved for dead-man's-switch alerting.
    """
    registry = CollectorRegistry()
    now_ts = time.time()

    status_gauge = Gauge(
        "backup_verification_status",
        "Result of the latest backup verification run (1 = OK, 0 = FAILED)",
        registry=registry,
    )
    status_gauge.set(1.0 if result.success else 0.0)

    last_run_gauge = Gauge(
        "backup_verification_last_run_timestamp_seconds",
        "UTC Unix timestamp of the latest backup verification attempt",
        registry=registry,
    )
    last_run_gauge.set(now_ts)

    if result.success:
        last_success_gauge = Gauge(
            "backup_verification_last_success_timestamp_seconds",
            "UTC Unix timestamp of the latest successful backup verification",
            registry=registry,
        )
        last_success_gauge.set(now_ts)

    if result.rpo_hours is not None:
        rpo_gauge = Gauge(
            "backup_verification_rpo_hours",
            "Age in hours of the latest verified backup snapshot/dump (RPO)",
            registry=registry,
        )
        rpo_gauge.set(result.rpo_hours)

    if result.rto_seconds is not None:
        rto_gauge = Gauge(
            "backup_verification_rto_seconds",
            "Restore duration in seconds measured during sandbox recovery (RTO)",
            registry=registry,
        )
        rto_gauge.set(result.rto_seconds)

    try:
        pushadd_to_gateway(
            pushgateway_url,
            job=job_name,
            registry=registry,
            grouping_key={"target": target_name, "target_type": target_type},
        )
        logger.info(
            f"Pushed verification metrics for '{target_name}' to Pushgateway ({pushgateway_url})."
        )
        return True
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to push metrics to Pushgateway ({pushgateway_url}): {e}")
        return False
