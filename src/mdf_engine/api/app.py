"""FastAPI `/api/v1/*` app bound by default to 127.0.0.1:8050."""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from mdf_engine.fiscal.exceptions import FloatMonetaryViolationError
from mdf_engine.hitl.exceptions import (
    HitlRevalidationError,
    HitlStateTransitionError,
    HitlTaskNotFoundError,
)
from mdf_engine.hitl.models import HitlDecision, HitlStatus
from mdf_engine.sdk import MultimodalFiscalEngine
from mdf_engine.shield.exceptions import ShieldError


def _assert_no_nested_floats(obj: object) -> None:
    if isinstance(obj, (float, bool)):
        raise ValueError("Binary float/bool is prohibited in fiscal corrections.")
    if isinstance(obj, dict):
        for val in obj.values():
            _assert_no_nested_floats(val)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_nested_floats(item)


class IngestRequest(BaseModel):
    """Base64 document upload payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filename: str | None = None
    content_base64: str
    persist_staging: bool = False


class VerifyXmlPdfRequest(BaseModel):
    """XML vs PDF reconciliation payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    xml_base64: str
    pdf_base64: str


class HitlResolveRequest(BaseModel):
    """HITL human resolution payload rejecting binary floats."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: HitlDecision
    reviewer_id: str
    justification: str
    corrections: dict[str, Any] | None = None

    @field_validator("corrections", mode="before")
    @classmethod
    def _reject_float_corrections(cls, value: object) -> object:
        if value is not None:
            _assert_no_nested_floats(value)
        return value


class EvalRequest(BaseModel):
    """DegradedDocEvalSuite trigger payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int = 42
    cases_per_profile: int = Field(default=8, ge=1, le=50)


def _decode_b64(raw: str, label: str) -> bytes:
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid base64 for {label}.") from exc


def create_app(engine: MultimodalFiscalEngine | None = None) -> FastAPI:
    """Create FastAPI application delegating to MultimodalFiscalEngine."""
    svc = engine or MultimodalFiscalEngine()
    api = FastAPI(title="multimodal-doc-fiscal-hitl-engine", version="0.1.0")

    @api.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "multimodal-doc-fiscal-hitl-engine"}

    @api.post("/api/v1/ingest")
    def ingest(req: IngestRequest) -> dict[str, Any]:
        raw = _decode_b64(req.content_base64, "content_base64")
        try:
            out = svc.ingest(raw, filename=req.filename, persist_staging=req.persist_staging)
        except (ShieldError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return out.model_dump(mode="json")

    @api.post("/api/v1/verify-xml-vs-pdf")
    def verify_xml_vs_pdf(req: VerifyXmlPdfRequest) -> dict[str, Any]:
        xml_bytes = _decode_b64(req.xml_base64, "xml_base64")
        pdf_bytes = _decode_b64(req.pdf_base64, "pdf_base64")
        try:
            res = svc.verify_xml_vs_pdf(xml_bytes, pdf_bytes)
        except (ShieldError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return res.model_dump(mode="json")

    @api.get("/api/v1/hitl/tasks")
    def hitl_list(
        status: Annotated[HitlStatus | None, Query()] = None,
    ) -> list[dict[str, Any]]:
        return [t.model_dump(mode="json") for t in svc.hitl_list(status=status)]

    @api.post("/api/v1/hitl/tasks/{task_id}/resolve")
    def hitl_resolve(task_id: str, req: HitlResolveRequest) -> dict[str, Any]:
        try:
            task, gold = svc.hitl_resolve(
                task_id,
                decision=req.decision,
                reviewer_id=req.reviewer_id,
                justification=req.justification,
                corrections=req.corrections,
            )
        except HitlTaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (
            HitlRevalidationError,
            HitlStateTransitionError,
            FloatMonetaryViolationError,
            ValueError,
        ) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "task": task.model_dump(mode="json"),
            "gold_record": gold.model_dump(mode="json") if gold is not None else None,
        }

    @api.get("/api/v1/hitl/verify-chain")
    def hitl_verify_chain() -> dict[str, Any]:
        return svc.hitl_verify_chain().model_dump(mode="json")

    @api.post("/api/v1/eval")
    def run_eval(req: EvalRequest) -> dict[str, Any]:
        _, exported = svc.run_eval(seed=req.seed, cases_per_profile=req.cases_per_profile)
        return exported

    return api


def run_server(host: str = "127.0.0.1", port: int = 8050) -> None:
    """Serve FastAPI locally on loopback 127.0.0.1:8050 by default."""
    uvicorn.run(create_app(), host=host, port=port)
