"""Pydantic v2 contracts for HITL tasks, gold fiscal records, and hash-chain audits."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from mdf_engine.fiscal.models import AlgebraicCheckResult, ExtractedFiscalDocument

HitlStatus = Literal["PENDING_REVIEW", "APPROVED", "CORRECTED", "REJECTED"]
HitlDecision = Literal["APPROVED", "CORRECTED", "REJECTED"]


class HitlTask(BaseModel):
    """Persistent HITL review task stored in SQLite WAL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str
    document_sha256: str
    status: HitlStatus
    reason: str
    document: ExtractedFiscalDocument
    algebraic_check: AlgebraicCheckResult
    created_at_utc: str
    resolved_at_utc: str | None = None
    reviewer_id: str | None = None
    justification: str | None = None
    latest_entry_hash: str


class GoldFiscalRecord(BaseModel):
    """Signed homologated fiscal record released only after 100% verification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gold_sha256: str
    document: ExtractedFiscalDocument
    algebraic_check: AlgebraicCheckResult
    hitl_task_id: str | None = None
    reviewer_id: str | None = None
    approved_at_utc: str


class HashChainVerificationResult(BaseModel):
    """Result of replaying and validating the SHA-256 HITL audit hash-chain."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    valid: bool
    total_entries: int
    broken_seq: int | None = None
    reason: str | None = None
