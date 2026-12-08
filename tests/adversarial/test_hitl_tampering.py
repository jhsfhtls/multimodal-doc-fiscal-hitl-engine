"""Adversarial tests for SQLite hash-chain tampering and float injection in HITL."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

import pytest

from mdf_engine import (
    AlgebraicFiscalVerifier,
    ClientPathShield,
    ExtractedFiscalDocument,
    FiscalLineItem,
    FloatMonetaryViolationError,
    HitlReviewQueue,
    compute_nfe_mod11_check_digit,
)


def _occluded_task(queue: HitlReviewQueue) -> str:
    prefix = "1326129999999900010055001000000101100000101"
    key = prefix + compute_nfe_mod11_check_digit(prefix)
    doc = ExtractedFiscalDocument(
        document_type="danfe_nfe",
        document_sha256="sha-tamper",
        access_key_44=key,
        invoice_number="101",
        series="1",
        issuer_cnpj="99999999000100",
        items=(
            FiscalLineItem(
                item_number=1,
                description="Item 1",
                quantity=Decimal("1.0000"),
                unit_price=Decimal("100.0000"),
                line_total=Decimal("100.0000"),
            ),
        ),
        subtotal_items=Decimal("100.0000"),
        invoice_total=None,
        status="REQUIRES_HITL",
    )
    check = AlgebraicFiscalVerifier().verify(doc)
    _, task = queue.evaluate_or_enqueue(doc, check, reason="Illegible total")
    assert task is not None
    return task.task_id


def test_detects_direct_sql_payload_tampering(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)
    task_id = _occluded_task(queue)
    queue.resolve(
        task_id,
        decision="CORRECTED",
        reviewer_id="auditor.carlos",
        justification="Original verified justification",
        corrections={"invoice_total": Decimal("100.0000")},
    )
    assert queue.verify_chain().valid is True

    with closing(sqlite3.connect(queue.db_path)) as conn:
        conn.execute("UPDATE hitl_audit_log SET justification = 'Tampered approval' WHERE seq = 2;")
        conn.commit()

    result = queue.verify_chain()
    assert result.valid is False
    assert result.broken_seq == 2


def test_detects_deleted_audit_row_in_hash_chain(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)
    t1 = _occluded_task(queue)
    t2 = _occluded_task(queue)
    queue.resolve(
        t1,
        decision="CORRECTED",
        reviewer_id="auditor.carlos",
        justification="Fix 1",
        corrections={"invoice_total": Decimal("100.0000")},
    )
    assert queue.verify_chain().total_entries == 3

    with closing(sqlite3.connect(queue.db_path)) as conn:
        conn.execute("DELETE FROM hitl_audit_log WHERE task_id = ? AND seq = 2;", (t2,))
        conn.commit()

    result = queue.verify_chain()
    assert result.valid is False
    assert result.broken_seq == 3


def test_rejects_float_in_hitl_corrections(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    queue = HitlReviewQueue(path_shield=shield)
    task_id = _occluded_task(queue)

    with pytest.raises(FloatMonetaryViolationError):
        queue.resolve(
            task_id,
            decision="CORRECTED",
            reviewer_id="auditor.carlos",
            justification="Float attempt",
            corrections={"invoice_total": 100.0},
        )
