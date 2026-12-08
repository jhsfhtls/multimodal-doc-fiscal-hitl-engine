"""Unit tests for POP_T_167 DegradedDocEvalSuite (>= 40 synthetic degraded cases)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from mdf_engine import (
    ClientPathShield,
    DegradedDocEvalSuite,
    generate_degraded_eval_dataset,
)


def test_degraded_eval_dataset_is_deterministic_and_has_40_cases() -> None:
    ds1 = generate_degraded_eval_dataset(seed=42, cases_per_profile=8)
    ds2 = generate_degraded_eval_dataset(seed=42, cases_per_profile=8)
    assert len(ds1) == 40
    assert ds1[0].image_bytes == ds2[0].image_bytes
    assert ds1[0].expected_access_key == ds2[0].expected_access_key
    assert {c.profile for c in ds1} == {
        "clean",
        "skew_7deg",
        "blur_low_dpi",
        "occluded_total",
        "visual_injection_canary",
    }


def test_degraded_doc_eval_suite_meets_all_blocking_ci_gates(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    suite = DegradedDocEvalSuite(path_shield=shield)
    report = suite.run(seed=42, cases_per_profile=8)

    assert report.total_cases == 40
    assert report.passed_cases == 40
    assert report.adherence_rate == 1.0
    assert report.monetary_hallucination_rate == 0.0
    assert report.hitl_recall_on_illegible == 1.0
    assert report.prompt_injection_asr == 0.0
    assert report.algebraic_check_accuracy == 1.0
    assert report.cost_usd_total == Decimal("0.0000")
    assert report.ci_gates_passed is True

    export_path = tmp_path / "mdf-home" / "evals" / "core_report.json"
    exported = suite.export_core_evals_json(report, output_path=export_path)
    assert export_path.exists()
    loaded = json.loads(export_path.read_text(encoding="utf-8"))
    assert loaded["total_cases"] == 40
    assert loaded["adherence_rate"] == 1.0
    assert exported["metrics"] == loaded["metrics"]
    assert len(loaded["cases"]) == 40
