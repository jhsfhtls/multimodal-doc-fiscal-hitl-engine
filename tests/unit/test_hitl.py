"""Unit tests for durable SQLite WAL HitlReviewQueue and algebraic re-verification."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pytest

from mdf_engine import (
    AlgebraicFiscalVerifier,
    BoundingBox,
    ClientPathShield,
    ExtractedFiscalDocument,
    FieldEvidenceSpan,
    FiscalLineItem,
    HitlRevalidationError,
    HitlReviewQueue,
    HitlStateTransitionError,
    HitlTaskNotFoundError,
    compute_nfe_mod11_check_digit,
)


def _valid_key() -> str:
    prefix = "1326129999999900010055001000000101100000101"
    return prefix + compute_nfe_mod11_check_digit(prefix)


def _doc(total: Decimal | None, *, occluded: bool = False) -> ExtractedFiscalDocument:
    spans = (
        (
            FieldEvidenceSpan(
                field_name="invoice_total",
                page=1,
                bbox=BoundingBox(x0=0.5, y0=0.8, x1=0.9, y1=0.9),
                raw_ocr_candidates=("R$ ___",),
                confidence=0.41,
                reason="Stamp occluded total.",
            ),
        )
        if occluded
        else ()
    )
    return ExtractedFiscalDocument(
        document_type="danfe_nfe",
        document_sha256="sha-doc-1",
        access_key_44=_valid_key(),
        invoice_number="101",
        series="1",
        issuer_cnpj="99999999000100",
        recipient_cnpj="88888888000100",
        items=(
            FiscalLineItem(
                item_number=1,
                description="Item 1",
                quantity=Decimal("2.0000"),
                unit_price=Decimal("150.0000"),
                line_total=Decimal("300.0000"),
            ),
        ),
        subtotal_items=Decimal("300.0000"),
        invoice_total=total,
        status="REQUIRES_HITL" if occluded else "VERIFIED",
        evidence_spans=spans,
    )


def test_sqlite_wal_and_direct_gold_release(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)

    with closing(sqlite3.connect(queue.db_path)) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"

    clean_doc = _doc(Decimal("300.0000"))
    check = AlgebraicFiscalVerifier().verify(clean_doc)
    gold, task = queue.evaluate_or_enqueue(clean_doc, check)
    assert task is None
    assert gold is not None
    assert gold.document.invoice_total == Decimal("300.0000")


def test_hitl_enqueue_revalidation_failure_then_human_correction(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)

    occluded_doc = _doc(None, occluded=True)
    check = AlgebraicFiscalVerifier().verify(occluded_doc)
    gold, task = queue.evaluate_or_enqueue(occluded_doc, check, reason="Occluded total")
    assert gold is None
    assert task is not None
    assert task.status == "PENDING_REVIEW"

    with pytest.raises(HitlRevalidationError):
        queue.resolve(
            task.task_id,
            decision="CORRECTED",
            reviewer_id="auditor.ana",
            justification="Digitado errado de proposito",
            corrections={"invoice_total": Decimal("300.0100")},
        )
    assert queue.get_task(task.task_id).status == "PENDING_REVIEW"

    resolved_task, gold_after = queue.resolve(
        task.task_id,
        decision="CORRECTED",
        reviewer_id="auditor.ana",
        justification="Confirmado no PDF original: R$ 300,00",
        corrections={"invoice_total": Decimal("300.0000")},
    )
    assert resolved_task.status == "CORRECTED"
    assert gold_after is not None
    assert gold_after.document.invoice_total == Decimal("300.0000")
    assert queue.verify_chain().valid is True
    assert queue.verify_chain().total_entries == 2


def test_hitl_rejection_and_state_transition_guards(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)

    with pytest.raises(HitlTaskNotFoundError):
        queue.get_task("hitl-missing")

    bad_doc = _doc(Decimal("300.0100"))
    check = AlgebraicFiscalVerifier().verify(bad_doc)
    _, task = queue.evaluate_or_enqueue(bad_doc, check)
    assert task is not None

    with pytest.raises(ValueError, match="mandatory"):
        queue.resolve(task.task_id, decision="REJECTED", reviewer_id="", justification="no")

    rejected, gold = queue.resolve(
        task.task_id,
        decision="REJECTED",
        reviewer_id="auditor.bruno",
        justification="Nota divergente do XML oficial",
    )
    assert rejected.status == "REJECTED"
    assert gold is None
    assert len(queue.list_tasks(status="REJECTED")) == 1

    with pytest.raises(HitlStateTransitionError):
        queue.resolve(
            task.task_id,
            decision="APPROVED",
            reviewer_id="auditor.bruno",
            justification="Tentativa duplicada",
        )
