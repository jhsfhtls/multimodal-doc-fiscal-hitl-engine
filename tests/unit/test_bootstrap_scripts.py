"""Unit tests validating deterministic bootstrap scripts for Windows and POSIX."""

from __future__ import annotations

from pathlib import Path


def test_bootstrap_scripts_exist_and_configure_venv_and_eval() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    ps1 = (repo_root / "scripts" / "bootstrap.ps1").read_text(encoding="utf-8")
    sh = (repo_root / "scripts" / "bootstrap.sh").read_text(encoding="utf-8")

    for content in (ps1, sh):
        assert ".venv" in content
        assert ".mdf-engine" in content
        assert '-e ".[dev]"' in content
        assert "eval --json" in content
    assert "set -euo pipefail" in sh
