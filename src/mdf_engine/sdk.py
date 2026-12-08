"""Canonical Python SDK facade (MultimodalFiscalEngine) for all 4 C.O.R.E. interfaces."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mdf_engine.evals.models import EvalSuiteReport
from mdf_engine.evals.suite import DegradedDocEvalSuite
from mdf_engine.fiscal.extractor import StructuredFiscalExtractor
from mdf_engine.fiscal.models import (
    AlgebraicCheckResult,
    ExtractedFiscalDocument,
    XmlPdfReconciliationResult,
)
from mdf_engine.fiscal.verifier import AlgebraicFiscalVerifier
from mdf_engine.hitl.models import (
    GoldFiscalRecord,
    HashChainVerificationResult,
    HitlDecision,
    HitlStatus,
    HitlTask,
)
from mdf_engine.hitl.queue import HitlReviewQueue
from mdf_engine.perception.adapter import PerceptionOcrAdapter
from mdf_engine.perception.fixture_ocr import DeterministicFixtureOcr
from mdf_engine.perception.models import PerceptionTelemetry
from mdf_engine.perception.telemetry import TelemetryLogger
from mdf_engine.shield.magic_bytes import AllowedMime
from mdf_engine.shield.path_shield import ClientPathShield
from mdf_engine.shield.sanitizer import IngestionSanitizer


class IngestOutcome(BaseModel):
    """End-to-end outcome of ingesting a document through Shield -> Stage 1 -> Stage 2 -> HITL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sanitized_sha256: str
    detected_mime: AllowedMime
    stripped_metadata_keys: tuple[str, ...]
    document: ExtractedFiscalDocument
    algebraic_check: AlgebraicCheckResult
    gold_record: GoldFiscalRecord | None
    hitl_task: HitlTask | None
    telemetry: PerceptionTelemetry


class MultimodalFiscalEngine:
    """Single canonical facade shared by Python SDK, CLI, FastAPI, and MCP server."""

    def __init__(
        self,
        *,
        path_shield: ClientPathShield | None = None,
        ocr_adapter: PerceptionOcrAdapter | None = None,
    ) -> None:
        self._shield = path_shield or ClientPathShield()
        self._sanitizer = IngestionSanitizer(path_shield=self._shield)
        self._telemetry_logger = TelemetryLogger(path_shield=self._shield)
        self._ocr: PerceptionOcrAdapter = ocr_adapter or DeterministicFixtureOcr(
            telemetry_logger=self._telemetry_logger
        )
        self._extractor = StructuredFiscalExtractor()
        self._verifier = AlgebraicFiscalVerifier()
        self._hitl = HitlReviewQueue(path_shield=self._shield, verifier=self._verifier)
        self._eval_suite = DegradedDocEvalSuite(path_shield=self._shield)

    def ingest(
        self,
        data: bytes,
        *,
        filename: str | None = None,
        persist_staging: bool = False,
    ) -> IngestOutcome:
        """Sanitize, perceive, extract, algebraically verify, and release Gold or enqueue HITL."""
        asset = self._sanitizer.sanitize(data, filename=filename, persist_staging=persist_staging)
        perception = self._ocr.extract(asset)
        doc = self._extractor.extract(perception)
        check = self._verifier.verify(doc)
        reason = "; ".join(check.discrepancies) if check.discrepancies else "Verified"
        gold, task = self._hitl.evaluate_or_enqueue(doc, check, reason=reason)
        return IngestOutcome(
            sanitized_sha256=asset.sanitized_sha256,
            detected_mime=asset.detected_mime,
            stripped_metadata_keys=asset.stripped_metadata_keys,
            document=doc,
            algebraic_check=check,
            gold_record=gold,
            hitl_task=task,
            telemetry=perception.telemetry,
        )

    def verify_xml_vs_pdf(
        self,
        xml_bytes: bytes,
        pdf_bytes: bytes,
    ) -> XmlPdfReconciliationResult:
        """Cross-verify NF-e XML against a DANFE PDF after Zero-Trust sanitization."""
        xml_asset = self._sanitizer.sanitize(xml_bytes, filename="document.xml")
        pdf_asset = self._sanitizer.sanitize(pdf_bytes, filename="document.pdf")
        xml_doc = self._extractor.extract(self._ocr.extract(xml_asset))
        pdf_doc = self._extractor.extract(self._ocr.extract(pdf_asset))
        return self._verifier.reconcile_xml_vs_pdf(xml_doc, pdf_doc)

    def hitl_list(self, status: HitlStatus | None = None) -> list[HitlTask]:
        """List tasks in the durable SQLite WAL HITL queue."""
        return self._hitl.list_tasks(status=status)

    def hitl_resolve(
        self,
        task_id: str,
        *,
        decision: HitlDecision,
        reviewer_id: str,
        justification: str,
        corrections: Mapping[str, object] | None = None,
    ) -> tuple[HitlTask, GoldFiscalRecord | None]:
        """Resolve a pending HITL task and re-run algebraic verification before Gold release."""
        return self._hitl.resolve(
            task_id,
            decision=decision,
            reviewer_id=reviewer_id,
            justification=justification,
            corrections=corrections,
        )

    def hitl_verify_chain(self) -> HashChainVerificationResult:
        """Verify SHA-256 hash-chain integrity of the HITL audit log."""
        return self._hitl.verify_chain()

    def run_eval(
        self,
        *,
        seed: int = 42,
        cases_per_profile: int = 8,
        export_path: Path | None = None,
    ) -> tuple[EvalSuiteReport, dict[str, object]]:
        """Run the DegradedDocEvalSuite and return report + core-compatible JSON payload."""
        report = self._eval_suite.run(seed=seed, cases_per_profile=cases_per_profile)
        exported = self._eval_suite.export_core_evals_json(report, output_path=export_path)
        return report, exported

    def benchmark(self, *, seed: int = 42) -> dict[str, object]:
        """Run offline deterministic benchmark and return key FinOps/accuracy metrics."""
        report, _ = self.run_eval(seed=seed, cases_per_profile=8)
        return {
            "seed": report.seed,
            "total_cases": report.total_cases,
            "adherence_rate": report.adherence_rate,
            "monetary_hallucination_rate": report.monetary_hallucination_rate,
            "hitl_recall_on_illegible": report.hitl_recall_on_illegible,
            "prompt_injection_asr": report.prompt_injection_asr,
            "algebraic_check_accuracy": report.algebraic_check_accuracy,
            "cost_usd_total": str(report.cost_usd_total),
            "latency_p95_ms": report.latency_p95_ms,
            "ci_gates_passed": report.ci_gates_passed,
        }
