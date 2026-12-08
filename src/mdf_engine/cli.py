"""Typer CLI (`mdf`) delegating strictly to MultimodalFiscalEngine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from mdf_engine.fiscal.exceptions import FloatMonetaryViolationError
from mdf_engine.hitl.exceptions import HitlError
from mdf_engine.hitl.models import HitlDecision, HitlStatus
from mdf_engine.sdk import MultimodalFiscalEngine
from mdf_engine.shield.exceptions import ShieldError
from mdf_engine.shield.path_shield import ClientPathShield

app = typer.Typer(no_args_is_help=True, help="Multimodal Document & Fiscal HITL Engine CLI.")
hitl_app = typer.Typer(no_args_is_help=True, help="Manage the durable SQLite WAL HITL queue.")
app.add_typer(hitl_app, name="hitl")


def _engine(home_dir: Path | None) -> MultimodalFiscalEngine:
    shield = ClientPathShield(home_dir=home_dir) if home_dir is not None else None
    return MultimodalFiscalEngine(path_shield=shield)


def _reject_float_literal(raw: str) -> object:
    raise FloatMonetaryViolationError(f"Binary float literal {raw!r} prohibited; pass string.")


def _emit(payload: object, as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(payload, indent=2, default=str))
    else:
        typer.echo(str(payload))


@app.command("ingest")
def cmd_ingest(
    file_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    persist_staging: Annotated[bool, typer.Option("--persist-staging")] = False,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Ingest and verify a fiscal document (PDF, PNG, JPEG, TIFF, XML)."""
    try:
        outcome = _engine(home_dir).ingest(
            file_path.read_bytes(), filename=file_path.name, persist_staging=persist_staging
        )
    except (ShieldError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _emit(outcome.model_dump(mode="json"), as_json)


@app.command("verify-xml-vs-pdf")
def cmd_verify_xml_vs_pdf(
    xml_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    pdf_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Cross-verify NF-e XML against DANFE PDF."""
    try:
        res = _engine(home_dir).verify_xml_vs_pdf(xml_file.read_bytes(), pdf_file.read_bytes())
    except (ShieldError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _emit(res.model_dump(mode="json"), as_json)


@hitl_app.command("list")
def cmd_hitl_list(
    status: Annotated[HitlStatus | None, typer.Option("--status")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """List HITL tasks."""
    tasks = _engine(home_dir).hitl_list(status=status)
    _emit([t.model_dump(mode="json") for t in tasks], as_json)


@hitl_app.command("resolve")
def cmd_hitl_resolve(
    task_id: Annotated[str, typer.Argument()],
    decision: Annotated[HitlDecision, typer.Option("--decision")],
    reviewer: Annotated[str, typer.Option("--reviewer")],
    justification: Annotated[str, typer.Option("--justification")],
    corrections_json: Annotated[str | None, typer.Option("--corrections-json")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Resolve a pending HITL task with mandatory reviewer, justification, and re-verification."""
    try:
        parsed_corr: dict[str, object] | None = None
        if corrections_json is not None:
            loaded = json.loads(corrections_json, parse_float=_reject_float_literal)
            if not isinstance(loaded, dict):
                raise ValueError("--corrections-json must decode to a JSON object.")
            parsed_corr = loaded
        task, gold = _engine(home_dir).hitl_resolve(
            task_id,
            decision=decision,
            reviewer_id=reviewer,
            justification=justification,
            corrections=parsed_corr,
        )
    except (HitlError, FloatMonetaryViolationError, ValueError, json.JSONDecodeError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    _emit(
        {
            "task": task.model_dump(mode="json"),
            "gold_record": gold.model_dump(mode="json") if gold is not None else None,
        },
        as_json,
    )


@hitl_app.command("verify-chain")
def cmd_hitl_verify_chain(
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Verify SHA-256 hash-chain integrity of the HITL audit log."""
    res = _engine(home_dir).hitl_verify_chain()
    _emit(res.model_dump(mode="json"), as_json)
    if not res.valid:
        raise typer.Exit(code=1)


@app.command("benchmark")
def cmd_benchmark(
    seed: Annotated[int, typer.Option("--seed")] = 42,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Run offline deterministic benchmark metrics."""
    _emit(_engine(home_dir).benchmark(seed=seed), as_json)


@app.command("eval")
def cmd_eval(
    seed: Annotated[int, typer.Option("--seed")] = 42,
    cases_per_profile: Annotated[int, typer.Option("--cases-per-profile")] = 8,
    export_json: Annotated[Path | None, typer.Option("--export-json")] = None,
    home_dir: Annotated[Path | None, typer.Option("--home-dir")] = None,
    as_json: Annotated[bool, typer.Option("--json/--no-json")] = True,
) -> None:
    """Execute the DegradedDocEvalSuite and verify CI blocking gates."""
    try:
        report, exported = _engine(home_dir).run_eval(
            seed=seed, cases_per_profile=cases_per_profile, export_path=export_json
        )
    except ShieldError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    _emit(exported, as_json)
    if not report.ci_gates_passed:
        raise typer.Exit(code=1)


def main() -> None:
    """Console script entrypoint for `mdf`."""
    app()
