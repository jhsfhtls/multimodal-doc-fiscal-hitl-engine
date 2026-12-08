"""FastAPI REST interface for multimodal-doc-fiscal-hitl-engine."""

from mdf_engine.api.app import create_app, run_server

__all__ = ["create_app", "run_server"]
