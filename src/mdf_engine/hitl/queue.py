"""Durable SQLite WAL HitlReviewQueue with SHA-256 hash-chain and re-verification."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Mapping
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from mdf_engine.fiscal.decimal_utils import to_fiscal_decimal
from mdf_engine.fiscal.models import AlgebraicCheckResult, ExtractedFiscalDocument
from mdf_engine.fiscal.verifier import AlgebraicFiscalVerifier
from mdf_engine.hitl.exceptions import (
    HitlRevalidationError,
    HitlStateTransitionError,
    HitlTaskNotFoundError,
)
from mdf_engine.hitl.models import (
    GoldFiscalRecord,
    HashChainVerificationResult,
    HitlDecision,
    HitlStatus,
    HitlTask,
)
from mdf_engine.shield.path_shield import ClientPathShield

_GENESIS_HASH = "GENESIS"
_DECIMAL_CORRECTION_FIELDS = frozenset(
    {
        "subtotal_items",
        "freight",
        "insurance",
        "other_expenses",
        "ipi",
        "icms_st",
        "total_discounts",
        "invoice_total",
    }
)
_STRING_CORRECTION_FIELDS = frozenset(
    {"access_key_44", "invoice_number", "series", "issuer_cnpj", "recipient_cnpj"}
)


class HitlReviewQueue:
    """SQLite WAL review queue enforcing Zero-Hallucination and hash-chain integrity."""

    def __init__(
        self,
        path_shield: ClientPathShield | None = None,
        verifier: AlgebraicFiscalVerifier | None = None,
    ) -> None:
        self._shield = path_shield or ClientPathShield()
        self._verifier = verifier or AlgebraicFiscalVerifier()
        self._db_path = self._shield.assert_safe_output_path(
            self._shield.home_dir / "hitl" / "review_queue.db"
        )
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @property
    def db_path(self) -> Path:
        """Return the validated SQLite WAL database path."""
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hitl_tasks (
                    task_id TEXT PRIMARY KEY,
                    document_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    document_json TEXT NOT NULL,
                    algebraic_check_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    resolved_at_utc TEXT,
                    reviewer_id TEXT,
                    justification TEXT,
                    latest_entry_hash TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hitl_audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    justification TEXT NOT NULL,
                    canonical_payload TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                """
            )
            conn.execute("COMMIT;")

    def evaluate_or_enqueue(
        self,
        doc: ExtractedFiscalDocument,
        check: AlgebraicCheckResult,
        reason: str = "Low-confidence or algebraic discrepancy requires human review.",
    ) -> tuple[GoldFiscalRecord | None, HitlTask | None]:
        """Release GoldFiscalRecord if 100% verified; otherwise enqueue to HITL."""
        if doc.status == "VERIFIED" and check.passed and not doc.evidence_spans:
            return self._build_gold_record(doc, check, hitl_task_id=None, reviewer_id=None), None
        task = self.enqueue(doc=doc, check=check, reason=reason)
        return None, task

    def enqueue(
        self,
        doc: ExtractedFiscalDocument,
        check: AlgebraicCheckResult,
        reason: str,
    ) -> HitlTask:
        """Persist a new PENDING_REVIEW task atomically and append to SHA-256 hash-chain."""
        task_id = f"hitl-{uuid.uuid4().hex[:12]}"
        now_utc = datetime.now(UTC).isoformat()
        doc_json = doc.model_dump_json()
        check_json = check.model_dump_json()

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                entry_hash = self._append_audit_entry(
                    conn=conn,
                    task_id=task_id,
                    event_type="ENQUEUED",
                    status="PENDING_REVIEW",
                    actor="system",
                    justification=reason,
                    document_json=doc_json,
                    created_at_utc=now_utc,
                )
                conn.execute(
                    """
                    INSERT INTO hitl_tasks (
                        task_id, document_sha256, status, reason, document_json,
                        algebraic_check_json, created_at_utc, resolved_at_utc,
                        reviewer_id, justification, latest_entry_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?);
                    """,
                    (
                        task_id,
                        doc.document_sha256,
                        "PENDING_REVIEW",
                        reason,
                        doc_json,
                        check_json,
                        now_utc,
                        entry_hash,
                    ),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

        return self.get_task(task_id)

    def get_task(self, task_id: str) -> HitlTask:
        """Fetch a single HITL task by ID."""
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM hitl_tasks WHERE task_id = ?;", (task_id,)).fetchone()
        if row is None:
            raise HitlTaskNotFoundError(f"HITL task not found: {task_id}")
        return self._row_to_task(row)

    def list_tasks(self, status: HitlStatus | None = None) -> list[HitlTask]:
        """List HITL tasks ordered by creation timestamp."""
        with closing(self._connect()) as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM hitl_tasks ORDER BY created_at_utc ASC;"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM hitl_tasks WHERE status = ? ORDER BY created_at_utc ASC;",
                    (status,),
                ).fetchall()
        return [self._row_to_task(row) for row in rows]

    def resolve(
        self,
        task_id: str,
        decision: HitlDecision,
        reviewer_id: str,
        justification: str,
        corrections: Mapping[str, object] | None = None,
        reference_date: date | None = None,
    ) -> tuple[HitlTask, GoldFiscalRecord | None]:
        """Resolve a PENDING_REVIEW task; re-verify algebra before releasing Gold record."""
        clean_reviewer = reviewer_id.strip()
        clean_justification = justification.strip()
        if not clean_reviewer or not clean_justification:
            raise ValueError("reviewer_id and justification are mandatory for HITL resolution.")

        existing = self.get_task(task_id)
        if existing.status != "PENDING_REVIEW":
            raise HitlStateTransitionError(
                f"Task {task_id} is already in terminal state '{existing.status}'."
            )

        candidate_doc = existing.document
        candidate_check = existing.algebraic_check
        gold: GoldFiscalRecord | None = None

        if decision in {"APPROVED", "CORRECTED"}:
            updates = self._sanitize_corrections(corrections or {})
            updates["status"] = "VERIFIED"
            updates["evidence_spans"] = ()
            candidate_doc = existing.document.model_copy(update=updates)
            candidate_check = self._verifier.verify(candidate_doc, reference_date=reference_date)
            if not candidate_check.passed:
                raise HitlRevalidationError(
                    "Human correction failed algebraic re-verification: "
                    + "; ".join(candidate_check.discrepancies)
                )
            gold = self._build_gold_record(
                candidate_doc, candidate_check, hitl_task_id=task_id, reviewer_id=clean_reviewer
            )

        now_utc = datetime.now(UTC).isoformat()
        doc_json = candidate_doc.model_dump_json()
        check_json = candidate_check.model_dump_json()

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                entry_hash = self._append_audit_entry(
                    conn=conn,
                    task_id=task_id,
                    event_type="RESOLVED",
                    status=decision,
                    actor=clean_reviewer,
                    justification=clean_justification,
                    document_json=doc_json,
                    created_at_utc=now_utc,
                )
                conn.execute(
                    """
                    UPDATE hitl_tasks
                    SET status = ?, document_json = ?, algebraic_check_json = ?,
                        resolved_at_utc = ?, reviewer_id = ?, justification = ?,
                        latest_entry_hash = ?
                    WHERE task_id = ?;
                    """,
                    (
                        decision,
                        doc_json,
                        check_json,
                        now_utc,
                        clean_reviewer,
                        clean_justification,
                        entry_hash,
                        task_id,
                    ),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

        return self.get_task(task_id), gold

    def verify_chain(self) -> HashChainVerificationResult:
        """Verify SHA-256 hash-chain integrity across every row in hitl_audit_log."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM hitl_audit_log ORDER BY seq ASC;").fetchall()

        expected_prev = _GENESIS_HASH
        for row in rows:
            seq = int(row["seq"])
            if row["prev_hash"] != expected_prev:
                return HashChainVerificationResult(
                    valid=False,
                    total_entries=len(rows),
                    broken_seq=seq,
                    reason=f"prev_hash mismatch at seq={seq}.",
                )
            canonical_payload = str(row["canonical_payload"])
            expected_hash = self._compute_hash(canonical_payload, expected_prev)
            if row["entry_hash"] != expected_hash:
                return HashChainVerificationResult(
                    valid=False,
                    total_entries=len(rows),
                    broken_seq=seq,
                    reason=f"entry_hash mismatch at seq={seq}.",
                )
            try:
                parsed = json.loads(canonical_payload)
            except json.JSONDecodeError:
                return HashChainVerificationResult(
                    valid=False,
                    total_entries=len(rows),
                    broken_seq=seq,
                    reason=f"Corrupted canonical_payload JSON at seq={seq}.",
                )
            for col in ("task_id", "event_type", "status", "actor", "justification"):
                if parsed.get(col) != row[col]:
                    return HashChainVerificationResult(
                        valid=False,
                        total_entries=len(rows),
                        broken_seq=seq,
                        reason=f"Column '{col}' diverged from signed payload at seq={seq}.",
                    )
            expected_prev = str(row["entry_hash"])

        return HashChainVerificationResult(valid=True, total_entries=len(rows))

    def _append_audit_entry(
        self,
        *,
        conn: sqlite3.Connection,
        task_id: str,
        event_type: str,
        status: HitlStatus,
        actor: str,
        justification: str,
        document_json: str,
        created_at_utc: str,
    ) -> str:
        last = conn.execute(
            "SELECT entry_hash FROM hitl_audit_log ORDER BY seq DESC LIMIT 1;"
        ).fetchone()
        prev_hash = str(last["entry_hash"]) if last is not None else _GENESIS_HASH
        canonical_payload = json.dumps(
            {
                "task_id": task_id,
                "event_type": event_type,
                "status": status,
                "actor": actor,
                "justification": justification,
                "document_sha256": hashlib.sha256(document_json.encode("utf-8")).hexdigest(),
                "created_at_utc": created_at_utc,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        entry_hash = self._compute_hash(canonical_payload, prev_hash)
        conn.execute(
            """
            INSERT INTO hitl_audit_log (
                task_id, event_type, status, actor, justification,
                canonical_payload, prev_hash, entry_hash, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                task_id,
                event_type,
                status,
                actor,
                justification,
                canonical_payload,
                prev_hash,
                entry_hash,
                created_at_utc,
            ),
        )
        return entry_hash

    @staticmethod
    def _compute_hash(canonical_payload: str, prev_hash: str) -> str:
        return hashlib.sha256(f"{canonical_payload}|{prev_hash}".encode()).hexdigest()

    @staticmethod
    def _sanitize_corrections(corrections: Mapping[str, object]) -> dict[str, object]:
        updates: dict[str, object] = {}
        for key, value in corrections.items():
            if key in _DECIMAL_CORRECTION_FIELDS:
                updates[key] = to_fiscal_decimal(value)
            elif key in _STRING_CORRECTION_FIELDS:
                updates[key] = None if value is None else str(value)
            elif key == "issue_date":
                if value is None or isinstance(value, date):
                    updates[key] = value
                else:
                    updates[key] = date.fromisoformat(str(value))
            else:
                raise ValueError(f"Unsupported correction field: {key}")
        return updates

    @staticmethod
    def _build_gold_record(
        doc: ExtractedFiscalDocument,
        check: AlgebraicCheckResult,
        *,
        hitl_task_id: str | None,
        reviewer_id: str | None,
    ) -> GoldFiscalRecord:
        now_utc = datetime.now(UTC).isoformat()
        canonical = f"{doc.model_dump_json()}|{check.model_dump_json()}"
        gold_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return GoldFiscalRecord(
            gold_sha256=gold_sha256,
            document=doc,
            algebraic_check=check,
            hitl_task_id=hitl_task_id,
            reviewer_id=reviewer_id,
            approved_at_utc=now_utc,
        )

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> HitlTask:
        status_raw = str(row["status"])
        status: HitlStatus
        if status_raw in {"PENDING_REVIEW", "APPROVED", "CORRECTED", "REJECTED"}:
            status = status_raw  # type: ignore[assignment]
        else:
            raise ValueError(f"Unexpected HITL task status in SQLite: {status_raw}")
        return HitlTask(
            task_id=str(row["task_id"]),
            document_sha256=str(row["document_sha256"]),
            status=status,
            reason=str(row["reason"]),
            document=ExtractedFiscalDocument.model_validate_json(str(row["document_json"])),
            algebraic_check=AlgebraicCheckResult.model_validate_json(
                str(row["algebraic_check_json"])
            ),
            created_at_utc=str(row["created_at_utc"]),
            resolved_at_utc=(
                str(row["resolved_at_utc"]) if row["resolved_at_utc"] is not None else None
            ),
            reviewer_id=str(row["reviewer_id"]) if row["reviewer_id"] is not None else None,
            justification=str(row["justification"]) if row["justification"] is not None else None,
            latest_entry_hash=str(row["latest_entry_hash"]),
        )
