from typing import Any

import pytest

from backup_verifier.metrics import VerificationResult, push_verification_metrics


def _sample_value(registry: Any, metric_name: str) -> float | None:
    for metric in registry.collect():
        if metric.name == metric_name:
            return float(metric.samples[0].value)
    return None


def test_push_verification_metrics_success_sets_all_gauges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_pushadd(
        gateway: str,
        job: str,
        registry: Any,
        grouping_key: dict[str, str] | None = None,
    ) -> None:
        captured["gateway"] = gateway
        captured["job"] = job
        captured["registry"] = registry
        captured["grouping_key"] = grouping_key

    monkeypatch.setattr("backup_verifier.metrics.pushadd_to_gateway", fake_pushadd)

    ok = push_verification_metrics(
        pushgateway_url="http://pushgateway:9091",
        target_name="demo_portal",
        target_type="restic",
        result=VerificationResult(success=True, rpo_hours=1.25, rto_seconds=0.45),
    )

    assert ok is True
    assert captured["gateway"] == "http://pushgateway:9091"
    assert captured["job"] == "backup_verifier"
    assert captured["grouping_key"] == {"target": "demo_portal", "target_type": "restic"}

    reg = captured["registry"]
    assert _sample_value(reg, "backup_verification_status") == 1.0
    assert _sample_value(reg, "backup_verification_rpo_hours") == pytest.approx(1.25)
    assert _sample_value(reg, "backup_verification_rto_seconds") == pytest.approx(0.45)
    assert _sample_value(reg, "backup_verification_last_run_timestamp_seconds") is not None
    assert _sample_value(reg, "backup_verification_last_success_timestamp_seconds") is not None


def test_push_verification_metrics_failure_omits_last_success_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_pushadd(
        gateway: str,
        job: str,
        registry: Any,
        grouping_key: dict[str, str] | None = None,
    ) -> None:
        captured["registry"] = registry

    monkeypatch.setattr("backup_verifier.metrics.pushadd_to_gateway", fake_pushadd)

    ok = push_verification_metrics(
        pushgateway_url="http://pushgateway:9091",
        target_name="orders_db",
        target_type="postgres",
        result=VerificationResult(success=False, rpo_hours=30.5, rto_seconds=None),
    )

    assert ok is True
    reg = captured["registry"]
    assert _sample_value(reg, "backup_verification_status") == 0.0
    assert _sample_value(reg, "backup_verification_rpo_hours") == pytest.approx(30.5)
    assert _sample_value(reg, "backup_verification_rto_seconds") is None
    assert _sample_value(reg, "backup_verification_last_run_timestamp_seconds") is not None
    assert _sample_value(reg, "backup_verification_last_success_timestamp_seconds") is None


def test_push_verification_metrics_handles_gateway_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_push(*_args: object, **_kwargs: object) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr("backup_verifier.metrics.pushadd_to_gateway", fail_push)

    ok = push_verification_metrics(
        pushgateway_url="http://unreachable:9091",
        target_name="demo_portal",
        target_type="restic",
        result=VerificationResult(success=True),
    )

    assert ok is False
