"""M0 preflight only: no network, package installation or engine execution.

Run from platform: python experiments/m0/probe_environment.py
The JSON output is evidence of local readiness, not an engine acceptance result.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[3]


def command(*args: str) -> dict:
    try:
        result = subprocess.run(
            args, cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
        )
        return {"exit_code": result.returncode, "stdout": result.stdout.strip(),
                "stderr": result.stderr.strip()}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"exit_code": None, "error": type(error).__name__}


def probe() -> dict:
    packages = {}
    for name in ("pyqlib", "numpy", "pandas", "scikit-learn", "lightgbm", "pytest"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    sources = {}
    for name, manifest in (("TradingAgents", "package.json"), ("qlib", "pyproject.toml")):
        folder = ROOT / "references" / name
        path = folder / manifest
        sources[name] = {
            "commit": command("git", "-C", str(folder), "rev-parse", "HEAD"),
            "manifest": str(path.relative_to(ROOT)),
            "manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None,
            "installed_locally": (folder / "node_modules").is_dir() if name == "TradingAgents" else packages["pyqlib"] is not None,
        }
    return {
        "scope": "M0 environment preflight; engine acceptance NOT executed",
        "network_used": False,
        "python": {"version": platform.python_version(), "executable": sys.executable},
        "node": command("node", "--version"),
        "python_packages": packages,
        "reference_sources": sources,
        "missing_qlib_packages": [name for name in ("pyqlib", "pandas", "scikit-learn", "lightgbm") if packages[name] is None],
        "pending": [
            "Confirm intended use before integrating purpose-restricted modules",
            "Validate isolated engine dependencies; Python 3.11 is the existing candidate, current runtime is recorded above",
            "Prepare versioned offline samples before Qlib conversion/train/predict/backtest",
            "Run actual engine event/cancellation experiments; fixture checks cannot establish engine compatibility",
        ],
    }


if __name__ == "__main__":
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
