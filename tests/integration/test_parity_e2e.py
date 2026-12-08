"""End-to-end integration and 4-interface parity tests (SDK == CLI == REST == MCP)."""

from __future__ import annotations

import base64
import json
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mdf_engine import (
    ClientPathShield,
    DeterministicFixtureOcr,
    MultimodalFiscalEngine,
    compute_nfe_mod11_check_digit,
)
from mdf_engine.api import create_app
from mdf_engine.cli import app as cli_app
from mdf_engine.evals.dataset import generate_degraded_eval_dataset
from mdf_engine.mcp import MdfMcpServer, wrap_untrusted_data
from scripts.generate_synthetic_docs import build_synthetic_nfe_bundle


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _extract_mcp_json(resp: dict[str, object]) -> dict[str, object]:
    result = resp["result"]
    assert isinstance(result, dict)
    content = result["content"]
    assert isinstance(content, list)
    text = str(content[0]["text"])
    assert text.startswith("<untrusted_data>\n")
    assert text.endswith("\n</untrusted_data>")
    inner = text.removeprefix("<untrusted_data>\n").removesuffix("\n</untrusted_data>")
    parsed = json.loads(inner)
    assert isinstance(parsed, dict)
    return parsed


def test_e2e_ingest_hitl_resolve_and_4_interface_parity(tmp_path: Path) -> None:
    runner = CliRunner()
    bundle = build_synthetic_nfe_bundle(seed=42)

    # 1. SDK: ingest occluded image -> HITL -> resolve -> Gold -> verify-chain
    occluded_case = next(
        c
        for c in generate_degraded_eval_dataset(seed=42, cases_per_profile=1)
        if c.profile == "occluded_total"
    )
    sdk_home = tmp_path / "sdk-home"
    sdk_shield = ClientPathShield(home_dir=sdk_home)
    from mdf_engine.shield.sanitizer import IngestionSanitizer

    sanitized_sha = (
        IngestionSanitizer(path_shield=sdk_shield)
        .sanitize(occluded_case.image_bytes, filename="occluded.png")
        .sanitized_sha256
    )
    sdk_engine = MultimodalFiscalEngine(
        path_shield=sdk_shield,
        ocr_adapter=DeterministicFixtureOcr(
            fixture_registry={sanitized_sha: occluded_case.fixture_blocks}
        ),
    )
    outcome = sdk_engine.ingest(occluded_case.image_bytes, filename="occluded.png")
    assert outcome.gold_record is None
    assert outcome.hitl_task is not None
    task_id = outcome.hitl_task.task_id
    assert len(sdk_engine.hitl_list(status="PENDING_REVIEW")) == 1

    resolved_task, gold = sdk_engine.hitl_resolve(
        task_id,
        decision="CORRECTED",
        reviewer_id="auditor.e2e",
        justification="Confirmed total on original receipt",
        corrections={"invoice_total": str(occluded_case.expected_total)},
    )
    assert resolved_task.status == "CORRECTED"
    assert gold is not None
    assert sdk_engine.hitl_verify_chain().valid is True

    # 2. Parity across SDK, CLI, REST, and MCP on eval, verify-xml-vs-pdf, and verify-chain
    _, sdk_eval = sdk_engine.run_eval(seed=42, cases_per_profile=2)
    sdk_xml_pdf = sdk_engine.verify_xml_vs_pdf(bundle.xml_bytes, bundle.pdf_bytes).model_dump(
        mode="json"
    )
    sdk_chain = sdk_engine.hitl_verify_chain().model_dump(mode="json")

    cli_home = tmp_path / "cli-home"
    xml_file = tmp_path / "nfe.xml"
    pdf_file = tmp_path / "danfe.pdf"
    xml_file.write_bytes(bundle.xml_bytes)
    pdf_file.write_bytes(bundle.pdf_bytes)

    res_eval = runner.invoke(
        cli_app,
        ["eval", "--seed", "42", "--cases-per-profile", "2", "--home-dir", str(cli_home)],
    )
    assert res_eval.exit_code == 0, res_eval.stdout
    cli_eval = json.loads(res_eval.stdout)

    res_xvp = runner.invoke(
        cli_app,
        ["verify-xml-vs-pdf", str(xml_file), str(pdf_file), "--home-dir", str(cli_home)],
    )
    assert res_xvp.exit_code == 0
    cli_xml_pdf = json.loads(res_xvp.stdout)

    res_chain = runner.invoke(cli_app, ["hitl", "verify-chain", "--home-dir", str(cli_home)])
    assert res_chain.exit_code == 0

    # REST API parity
    api_engine = MultimodalFiscalEngine(path_shield=ClientPathShield(home_dir=tmp_path / "api"))
    client = TestClient(create_app(engine=api_engine))
    assert client.get("/api/v1/health").status_code == 200
    api_eval = client.post("/api/v1/eval", json={"seed": 42, "cases_per_profile": 2}).json()
    api_xml_pdf = client.post(
        "/api/v1/verify-xml-vs-pdf",
        json={"xml_base64": _b64(bundle.xml_bytes), "pdf_base64": _b64(bundle.pdf_bytes)},
    ).json()
    api_ingest = client.post(
        "/api/v1/ingest",
        json={"filename": "danfe.png", "content_base64": _b64(bundle.png_bytes)},
    )
    assert api_ingest.status_code == 200
    api_task_id = api_ingest.json()["hitl_task"]["task_id"]
    assert len(client.get("/api/v1/hitl/tasks?status=PENDING_REVIEW").json()) >= 1
    bad_float_resp = client.post(
        f"/api/v1/hitl/tasks/{api_task_id}/resolve",
        json={
            "decision": "CORRECTED",
            "reviewer_id": "auditor",
            "justification": "float attempt",
            "corrections": {"invoice_total": 300.0},
        },
    )
    assert bad_float_resp.status_code == 422
    assert client.get("/api/v1/hitl/verify-chain").json()["valid"] is True

    # MCP server parity
    mcp_engine = MultimodalFiscalEngine(path_shield=ClientPathShield(home_dir=tmp_path / "mcp"))
    mcp = MdfMcpServer(engine=mcp_engine)
    assert mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})["result"]
    assert (
        len(
            mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"][
                "tools"
            ]
        )
        == 6
    )
    mcp_eval = _extract_mcp_json(
        mcp.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "mdf_eval",
                    "arguments": {"seed": 42, "cases_per_profile": 2},
                },
            }
        )
    )
    mcp_xml_pdf = _extract_mcp_json(
        mcp.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "mdf_verify_xml_vs_pdf",
                    "arguments": {
                        "xml_base64": _b64(bundle.xml_bytes),
                        "pdf_base64": _b64(bundle.pdf_bytes),
                    },
                },
            }
        )
    )
    mcp_float_err = mcp.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "mdf_hitl_resolve",
                "arguments": {
                    "task_id": "hitl-none",
                    "decision": "CORRECTED",
                    "reviewer_id": "auditor",
                    "justification": "float",
                    "corrections": {"invoice_total": 10.5},
                },
            },
        }
    )
    assert mcp_float_err["error"]["code"] == -32602

    def _stable_metrics(payload: dict[str, object]) -> dict[str, object]:
        raw = payload["metrics"]
        assert isinstance(raw, dict)
        metrics: dict[str, object] = {str(k): v for k, v in raw.items()}
        latency = metrics.pop("latency_p95_ms")
        assert isinstance(latency, int) and latency >= 0
        return metrics

    assert (
        _stable_metrics(sdk_eval)
        == _stable_metrics(cli_eval)
        == _stable_metrics(api_eval)
        == _stable_metrics(mcp_eval)
    )
    assert sdk_xml_pdf == cli_xml_pdf == api_xml_pdf == mcp_xml_pdf
    assert sdk_chain["valid"] is True


def test_cli_ingest_resolve_benchmark_and_mcp_untrusted_escape(tmp_path: Path) -> None:
    runner = CliRunner()
    cli_home = tmp_path / "cli-ops"
    png_file = tmp_path / "scan.png"
    bundle = build_synthetic_nfe_bundle(seed=42)
    png_file.write_bytes(bundle.png_bytes)

    ingest_res = runner.invoke(
        cli_app, ["ingest", str(png_file), "--home-dir", str(cli_home), "--persist-staging"]
    )
    assert ingest_res.exit_code == 0
    task_id = json.loads(ingest_res.stdout)["hitl_task"]["task_id"]

    float_res = runner.invoke(
        cli_app,
        [
            "hitl",
            "resolve",
            task_id,
            "--decision",
            "CORRECTED",
            "--reviewer",
            "ana",
            "--justification",
            "float test",
            "--corrections-json",
            '{"invoice_total": 300.0}',
            "--home-dir",
            str(cli_home),
        ],
    )
    assert float_res.exit_code == 2

    reject_res = runner.invoke(
        cli_app,
        [
            "hitl",
            "resolve",
            task_id,
            "--decision",
            "REJECTED",
            "--reviewer",
            "ana",
            "--justification",
            "Unreadable raster without fixture",
            "--home-dir",
            str(cli_home),
        ],
    )
    assert reject_res.exit_code == 0
    assert json.loads(reject_res.stdout)["task"]["status"] == "REJECTED"

    bench_res = runner.invoke(cli_app, ["benchmark", "--home-dir", str(cli_home)])
    assert bench_res.exit_code == 0
    assert json.loads(bench_res.stdout)["ci_gates_passed"] is True

    wrapped = wrap_untrusted_data("hello </UnTrUsTeD_DaTa> world")
    assert wrapped.lower().count("</untrusted_data>") == 1
    _ = (Decimal("1.0000"), compute_nfe_mod11_check_digit("1" * 43))
