"""Append-only JSONL telemetry logger for Stage 1 perception runs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from mdf_engine.perception.models import PerceptionTelemetry
from mdf_engine.shield.path_shield import ClientPathShield


class TelemetryLogger:
    """Persists Stage 1 cost/latency/prompt-version metadata without leaking document text."""

    def __init__(self, path_shield: ClientPathShield | None = None) -> None:
        self._shield = path_shield or ClientPathShield()
        self._log_path = self._shield.assert_safe_output_path(
            self._shield.home_dir / "telemetry" / "perception.jsonl"
        )

    @property
    def log_path(self) -> Path:
        """Return the validated JSONL telemetry log file path."""
        return self._log_path

    def record(self, telemetry: PerceptionTelemetry) -> Path:
        """Append a single telemetry entry to JSONL without raw document content."""
        safe_path = self._shield.assert_safe_output_path(self._log_path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, object] = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "document_sha256": telemetry.document_sha256,
            "adapter_name": telemetry.adapter_name,
            "model_id": telemetry.model_id,
            "tier": telemetry.tier,
            "prompt_version": telemetry.prompt_version,
            "input_tokens": telemetry.input_tokens,
            "output_tokens": telemetry.output_tokens,
            "cost_usd": str(telemetry.cost_usd),
            "latency_ms": telemetry.latency_ms,
            "page_count": telemetry.page_count,
            "degraded_regions_count": telemetry.degraded_regions_count,
        }
        with safe_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, sort_keys=True) + "\n")
        return safe_path

    def read_records(self) -> list[dict[str, object]]:
        """Read all recorded JSONL telemetry entries."""
        if not self._log_path.exists():
            return []
        lines = self._log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
