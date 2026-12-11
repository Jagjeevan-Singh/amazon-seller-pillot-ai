"""Repository-root fallback entrypoint for Vercel's Python builder."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from sellerpilot.main import app  # noqa: E402

__all__ = ["app"]
