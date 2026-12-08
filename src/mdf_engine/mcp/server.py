"""JSON-RPC 2.0 stdio MCP server (`mdf-mcp`) delegating to MultimodalFiscalEngine."""

from __future__ import annotations

import base64
import json
import re
import sys
from typing import Any

from mdf_engine.fiscal.exceptions import FloatMonetaryViolationError
from mdf_engine.hitl.exceptions import HitlError
from mdf_engine.hitl.models import HitlDecision, HitlStatus
from mdf_engine.sdk import MultimodalFiscalEngine
from mdf_engine.shield.exceptions import ShieldError

_CLOSING_UNTRUSTED_RE = re.compile(r"</\s*untrusted_data\s*>", re.IGNORECASE)

_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "mdf_ingest",
        "description": "Sanitize and audit a base64 document into Gold or HITL queue.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["content_base64"],
            "properties": {
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "persist_staging": {"type": "boolean"},
            },
        },
    },
    {
        "name": "mdf_verify_xml_vs_pdf",
        "description": "Cross-check base64 NF-e XML against base64 DANFE PDF.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["xml_base64", "pdf_base64"],
            "properties": {
                "xml_base64": {"type": "string"},
                "pdf_base64": {"type": "string"},
            },
        },
    },
    {
        "name": "mdf_hitl_list",
        "description": "List tasks in the durable SQLite WAL HITL queue.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"status": {"type": "string"}},
        },
    },
    {
        "name": "mdf_hitl_resolve",
        "description": "Resolve a pending HITL task with algebraic re-verification.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["task_id", "decision", "reviewer_id", "justification"],
            "properties": {
                "task_id": {"type": "string"},
                "decision": {"type": "string"},
                "reviewer_id": {"type": "string"},
                "justification": {"type": "string"},
                "corrections": {"type": "object"},
            },
        },
    },
    {
        "name": "mdf_hitl_verify_chain",
        "description": "Verify SHA-256 hash-chain integrity of the HITL audit log.",
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
    },
    {
        "name": "mdf_eval",
        "description": "Run DegradedDocEvalSuite and return POP_T_167 metrics.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "seed": {"type": "integer"},
                "cases_per_profile": {"type": "integer"},
            },
        },
    },
)


def wrap_untrusted_data(raw_text: str) -> str:
    """Wrap external MCP tool output in escaped <untrusted_data> tags (OWASP LLM01)."""
    escaped = _CLOSING_UNTRUSTED_RE.sub("&lt;/untrusted_data&gt;", raw_text)
    return f"<untrusted_data>\n{escaped}\n</untrusted_data>"


def _reject_nested_floats(obj: object) -> None:
    if isinstance(obj, float):
        raise FloatMonetaryViolationError("Binary float is prohibited in MCP JSON-RPC params.")
    if isinstance(obj, dict):
        for val in obj.values():
            _reject_nested_floats(val)
    elif isinstance(obj, list):
        for item in obj:
            _reject_nested_floats(item)


class MdfMcpServer:
    """Governed JSON-RPC 2.0 server wrapping tool outputs in <untrusted_data>."""

    def __init__(self, engine: MultimodalFiscalEngine | None = None) -> None:
        self._engine = engine or MultimodalFiscalEngine()

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a single JSON-RPC 2.0 request."""
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}

        try:
            _reject_nested_floats(params)
        except FloatMonetaryViolationError as exc:
            return self._error(req_id, -32602, str(exc))

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "mdf-mcp", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": list(_TOOLS)}}
        if method == "tools/call":
            return self._call_tool(req_id, params)
        return self._error(req_id, -32601, f"Method not found: {method}")

    def _call_tool(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return self._error(req_id, -32602, "Tool arguments must be an object.")

        try:
            payload = self._dispatch_tool(str(name), args)
        except (ShieldError, HitlError, FloatMonetaryViolationError, ValueError, KeyError) as exc:
            return self._error(req_id, -32602, str(exc))

        wrapped = wrap_untrusted_data(json.dumps(payload, indent=2, default=str))
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": wrapped}], "isError": False},
        }

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> object:
        if name == "mdf_ingest":
            raw = base64.b64decode(str(args["content_base64"]), validate=True)
            fn = args.get("filename")
            out = self._engine.ingest(
                raw,
                filename=str(fn) if fn is not None else None,
                persist_staging=bool(args.get("persist_staging", False)),
            )
            return out.model_dump(mode="json")
        if name == "mdf_verify_xml_vs_pdf":
            xml_b = base64.b64decode(str(args["xml_base64"]), validate=True)
            pdf_b = base64.b64decode(str(args["pdf_base64"]), validate=True)
            return self._engine.verify_xml_vs_pdf(xml_b, pdf_b).model_dump(mode="json")
        if name == "mdf_hitl_list":
            st: HitlStatus | None = args.get("status")
            return [t.model_dump(mode="json") for t in self._engine.hitl_list(status=st)]
        if name == "mdf_hitl_resolve":
            dec: HitlDecision = args["decision"]
            task, gold = self._engine.hitl_resolve(
                str(args["task_id"]),
                decision=dec,
                reviewer_id=str(args["reviewer_id"]),
                justification=str(args["justification"]),
                corrections=args.get("corrections"),
            )
            return {
                "task": task.model_dump(mode="json"),
                "gold_record": gold.model_dump(mode="json") if gold is not None else None,
            }
        if name == "mdf_hitl_verify_chain":
            return self._engine.hitl_verify_chain().model_dump(mode="json")
        if name == "mdf_eval":
            _, exported = self._engine.run_eval(
                seed=int(args.get("seed", 42)),
                cases_per_profile=int(args.get("cases_per_profile", 8)),
            )
            return exported
        raise ValueError(f"Unknown tool: {name}")

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def main() -> None:
    """Stdio JSON-RPC 2.0 loop for `mdf-mcp`."""
    server = MdfMcpServer()
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        req = json.loads(stripped)
        resp = server.handle_request(req)
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
