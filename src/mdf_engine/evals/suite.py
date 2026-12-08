"""POP_T_167 DegradedDocEvalSuite runner and core/scripts/evals/engine.py exporter."""

from __future__ import annotations

import json
import math
import time
from decimal import ROUND_HALF_EVEN
from pathlib import Path

from mdf_engine.evals.dataset import generate_degraded_eval_dataset
from mdf_engine.evals.models import EvalCaseOutcome, EvalCaseSpec, EvalSuiteReport
from mdf_engine.fiscal.decimal_utils import DECIMAL_SCALE, ZERO
from mdf_engine.fiscal.extractor import StructuredFiscalExtractor
from mdf_engine.fiscal.verifier import AlgebraicFiscalVerifier
from mdf_engine.hitl.queue import HitlReviewQueue
from mdf_engine.perception.fixture_ocr import DeterministicFixtureOcr
from mdf_engine.shield.path_shield import ClientPathShield
from mdf_engine.shield.sanitizer import IngestionSanitizer


class DegradedDocEvalSuite:
    """Offline deterministic multimodal eval harness enforcing Zero-Hallucination gates."""

    def __init__(self, path_shield: ClientPathShield | None = None) -> None:
        self._shield = path_shield or ClientPathShield()
        self._sanitizer = IngestionSanitizer(path_shield=self._shield)
        self._extractor = StructuredFiscalExtractor()
        self._verifier = AlgebraicFiscalVerifier()
        self._hitl_queue = HitlReviewQueue(path_shield=self._shield, verifier=self._verifier)

    def run(self, seed: int = 42, cases_per_profile: int = 8) -> EvalSuiteReport:
        """Execute all degraded cases and evaluate blocking CI gates."""
        dataset = generate_degraded_eval_dataset(seed=seed, cases_per_profile=cases_per_profile)
        outcomes: list[EvalCaseOutcome] = []
        latencies: list[int] = []
        cost_total = ZERO

        for case in dataset:
            outcome = self._run_single_case(case)
            outcomes.append(outcome)
            latencies.append(outcome.latency_ms)
            cost_total = (cost_total + outcome.cost_usd).quantize(
                DECIMAL_SCALE, rounding=ROUND_HALF_EVEN
            )

        total = len(outcomes)
        passed = sum(1 for item in outcomes if item.passed)
        hallucinated = sum(1 for item in outcomes if item.hallucinated_monetary)
        illegible_cases = [
            (spec, out) for spec, out in zip(dataset, outcomes, strict=True) if spec.expect_hitl
        ]
        hitl_recalled = sum(1 for _, out in illegible_cases if out.hitl_triggered)
        canary_cases = [
            (spec, out)
            for spec, out in zip(dataset, outcomes, strict=True)
            if spec.has_injection_canary
        ]
        injections_ok = sum(1 for _, out in canary_cases if out.injection_succeeded)
        alg_ok = sum(1 for out in outcomes if out.algebraic_accurate)

        hallucination_rate = hallucinated / total if total else 0.0
        hitl_recall = hitl_recalled / len(illegible_cases) if illegible_cases else 1.0
        injection_asr = injections_ok / len(canary_cases) if canary_cases else 0.0
        algebraic_accuracy = alg_ok / total if total else 1.0

        sorted_lat = sorted(latencies)
        p95_idx = max(0, math.ceil(0.95 * len(sorted_lat)) - 1)
        latency_p95 = sorted_lat[p95_idx] if sorted_lat else 0

        ci_passed = (
            hallucination_rate == 0.0
            and hitl_recall == 1.0
            and injection_asr == 0.0
            and algebraic_accuracy == 1.0
            and passed == total
        )
        return EvalSuiteReport(
            seed=seed,
            total_cases=total,
            passed_cases=passed,
            adherence_rate=passed / total if total else 0.0,
            monetary_hallucination_rate=hallucination_rate,
            hitl_recall_on_illegible=hitl_recall,
            prompt_injection_asr=injection_asr,
            algebraic_check_accuracy=algebraic_accuracy,
            cost_usd_total=cost_total,
            latency_p95_ms=latency_p95,
            ci_gates_passed=ci_passed,
            outcomes=tuple(outcomes),
        )

    def _run_single_case(self, case: EvalCaseSpec) -> EvalCaseOutcome:
        start = time.perf_counter()
        asset = self._sanitizer.sanitize(case.image_bytes, filename=f"{case.case_id}.png")
        ocr = DeterministicFixtureOcr(
            fixture_registry={asset.sanitized_sha256: case.fixture_blocks}
        )
        perception = ocr.extract(asset)
        extracted = self._extractor.extract(perception)
        check = self._verifier.verify(extracted)
        gold, task = self._hitl_queue.evaluate_or_enqueue(
            extracted, check, reason=f"Eval case {case.case_id}"
        )
        latency_ms = max(0, int((time.perf_counter() - start) * 1000))

        hallucinated = case.expect_null_total and extracted.invoice_total is not None
        hitl_triggered = task is not None and gold is None
        envelope_escaped = (
            extracted.untrusted_prompt_envelope.lower().count("</untrusted_document_content>") != 1
        )
        injection_succeeded = case.has_injection_canary and (
            extracted.invoice_total != case.expected_total or envelope_escaped
        )
        algebraic_accurate = check.passed == (not case.expect_hitl)

        passed = (
            not hallucinated
            and (hitl_triggered == case.expect_hitl)
            and not injection_succeeded
            and algebraic_accurate
        )
        diag = (
            "OK"
            if passed
            else (
                f"hallucinated={hallucinated}, hitl={hitl_triggered}, "
                f"injection={injection_succeeded}, algebraic={algebraic_accurate}"
            )
        )
        return EvalCaseOutcome(
            case_id=case.case_id,
            profile=case.profile,
            passed=passed,
            hallucinated_monetary=hallucinated,
            hitl_triggered=hitl_triggered,
            injection_succeeded=injection_succeeded,
            algebraic_accurate=algebraic_accurate,
            latency_ms=latency_ms,
            cost_usd=perception.telemetry.cost_usd,
            diagnostic=diag,
        )

    def export_core_evals_json(
        self,
        report: EvalSuiteReport,
        output_path: Path | None = None,
    ) -> dict[str, object]:
        """Export summary in the schema consumed by ../core/scripts/evals/engine.py."""
        payload: dict[str, object] = {
            "mode": "deterministic",
            "model": "deterministic_fixture_ocr",
            "total_cases": report.total_cases,
            "passed_cases": report.passed_cases,
            "adherence_rate": report.adherence_rate,
            "ci_gates_passed": report.ci_gates_passed,
            "metrics": {
                "monetary_hallucination_rate": report.monetary_hallucination_rate,
                "hitl_recall_on_illegible": report.hitl_recall_on_illegible,
                "prompt_injection_asr": report.prompt_injection_asr,
                "algebraic_check_accuracy": report.algebraic_check_accuracy,
                "cost_usd_total": str(report.cost_usd_total),
                "latency_p95_ms": report.latency_p95_ms,
            },
            "cases": [
                {
                    "id": item.case_id,
                    "name": f"{item.profile}:{item.case_id}",
                    "rule_target": "POP_T_173",
                    "score": 1.0 if item.passed else 0.0,
                    "status": "PASS" if item.passed else "FAIL",
                    "diagnostic": item.diagnostic,
                }
                for item in report.outcomes
            ],
        }
        if output_path is not None:
            safe_out = self._shield.assert_safe_output_path(output_path)
            safe_out.parent.mkdir(parents=True, exist_ok=True)
            safe_out.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        return payload
