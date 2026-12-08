"""Multimodal AI Evals harness with controlled document degradation."""

from mdf_engine.evals.dataset import generate_degraded_eval_dataset
from mdf_engine.evals.models import (
    DegradationProfile,
    EvalCaseOutcome,
    EvalCaseSpec,
    EvalSuiteReport,
)
from mdf_engine.evals.suite import DegradedDocEvalSuite

__all__ = [
    "DegradationProfile",
    "DegradedDocEvalSuite",
    "EvalCaseOutcome",
    "EvalCaseSpec",
    "EvalSuiteReport",
    "generate_degraded_eval_dataset",
]
