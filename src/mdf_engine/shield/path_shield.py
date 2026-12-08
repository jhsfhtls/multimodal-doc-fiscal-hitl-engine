"""ClientPathShield enforcing POP_T_154 stateless Open-Core boundaries."""

from __future__ import annotations

import os
from pathlib import Path

from mdf_engine.shield.exceptions import UnsafeClientPathError


def _is_within(child: Path, parent: Path) -> bool:
    """Return True if child resolves inside parent (or equals parent)."""
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


class ClientPathShield:
    """Prevents client artifacts and runtime state from entering public or core repos."""

    def __init__(
        self,
        home_dir: Path | None = None,
        repo_root: Path | None = None,
    ) -> None:
        default_repo = Path(__file__).resolve().parents[3]
        self._repo_root = (repo_root or default_repo).resolve()
        self._protected_roots: tuple[Path, ...] = (
            self._repo_root,
            (self._repo_root.parent / "core").resolve(),
        )
        env_home = os.environ.get("MDF_ENGINE_HOME")
        raw_home = home_dir or (Path(env_home) if env_home else Path.home() / ".mdf-engine")
        self._home_dir = raw_home.resolve()
        self.assert_safe_output_path(self._home_dir)

    @property
    def home_dir(self) -> Path:
        """Return the validated runtime home directory."""
        return self._home_dir

    @property
    def protected_roots(self) -> tuple[Path, ...]:
        """Return repository roots where runtime artifacts must never be written."""
        return self._protected_roots

    def assert_safe_output_path(self, target: Path) -> Path:
        """Verify target does not resolve inside protected Open-Core or core repos."""
        resolved = target.resolve()
        for root in self._protected_roots:
            if _is_within(resolved, root):
                raise UnsafeClientPathError(
                    f"Refusing to write runtime/client data inside protected root: {root}"
                )
        return resolved

    def staging_dir(self) -> Path:
        """Return (and create if absent) the isolated local staging directory."""
        path = self.assert_safe_output_path(self._home_dir / "staging")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def stage_bytes(self, filename: str, content: bytes) -> Path:
        """Persist sanitized bytes into staging using a single-segment safe filename."""
        safe_name = Path(filename).name
        if not safe_name or safe_name in {".", ".."}:
            raise UnsafeClientPathError("Invalid staging filename.")
        target = self.assert_safe_output_path(self.staging_dir() / safe_name)
        target.write_bytes(content)
        return target
