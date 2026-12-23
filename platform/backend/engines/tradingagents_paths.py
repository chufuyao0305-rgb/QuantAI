"""Resolve the pinned TradingAgents engine directory without hard-coding `.tmp`.

Resolution order:
1. `QUANTAI_TRADINGAGENTS_DIR` environment variable (explicit deployment override)
2. `platform/vendor/tradingagents/locked-14413379` (formal packaged runtime path)
3. `platform/.tmp/m0-tradingagents/locked-14413379` (legacy local dev fallback)
"""
from __future__ import annotations

import os
from pathlib import Path

LOCKED_SUBDIR = "locked-14413379"


def platform_root() -> Path:
    return Path(__file__).resolve().parents[2]


def resolve_engine_dir(base_platform: Path | None = None) -> Path:
    override = os.environ.get("QUANTAI_TRADINGAGENTS_DIR", "").strip()
    if override:
        return Path(override).resolve()
    root = (base_platform or platform_root()).resolve()
    vendor = root / "vendor" / "tradingagents" / LOCKED_SUBDIR
    if vendor.exists():
        return vendor
    legacy = root / ".tmp" / "m0-tradingagents" / LOCKED_SUBDIR
    if legacy.exists():
        return legacy
    return vendor
