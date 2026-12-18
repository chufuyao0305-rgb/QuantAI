"""Cross-platform resolver for the isolated Qlib Python interpreter.

Precedence:
1. `QUANTAI_QLIB_PYTHON` environment variable (explicit override for Linux/Docker/CI).
2. `<platform>/.venv-m0-qlib/Scripts/python.exe` (Windows) or `bin/python` (POSIX).
3. Current `sys.executable` if `qlib` is importable in the active environment.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys


def resolve_qlib_python() -> Path:
    override = os.environ.get("QUANTAI_QLIB_PYTHON", "").strip()
    if override:
        p = Path(override)
        if p.is_file():
            return p
    platform_dir = Path(__file__).resolve().parents[2]
    rel = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    candidate = platform_dir / ".venv-m0-qlib" / rel
    if candidate.is_file():
        return candidate
    alt = platform_dir / ".venv-qlib" / rel
    if alt.is_file():
        return alt
    return Path(sys.executable)
