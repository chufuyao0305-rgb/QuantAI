"""P1: Immutable PIT Data Lake Version Tags & Drift Verification.

Allows researchers to freeze an auditable, cryptographically hashed version tag
of the entire local PIT Data Lake (daily bars, fundamentals, valuations,
moneyflow, reference tables) so backtests, factor evaluations, and ML training
runs can verify reproducibility and detect any subsequent data drift.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

import pit_lake

_MAX_TAGS = 100


def versions_dir() -> Path:
    d = pit_lake.lake_root() / "_versions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_path() -> Path:
    return versions_dir() / "_index.json"


def _load_index() -> list[dict[str, Any]]:
    p = _index_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def _save_index(items: list[dict[str, Any]]) -> None:
    pit_lake._atomic_write_bytes(
        _index_path(),
        json.dumps(items[:_MAX_TAGS], ensure_ascii=False, indent=2).encode("utf-8"),
    )


def _capture_inventory() -> dict[str, Any]:
    """Compute a deterministic fingerprint over all immutable Parquet/manifest partitions."""
    root = pit_lake.lake_root()
    domains = {
        "bars": sorted((root / "bars").glob("*.parquet")) if (root / "bars").exists() else [],
        "fundamentals": sorted((root / "fundamentals").glob("*.parquet")) if (root / "fundamentals").exists() else [],
        "valuations": sorted((root / "valuations").glob("*.parquet")) if (root / "valuations").exists() else [],
        "moneyflow": sorted((root / "moneyflow").glob("*.parquet")) if (root / "moneyflow").exists() else [],
        "reference": sorted((root / "reference").glob("*")) if (root / "reference").exists() else [],
    }
    domain_fingerprints: dict[str, str] = {}
    domain_counts: dict[str, int] = {}
    file_entries: dict[str, dict[str, Any]] = {}
    overall_hasher = sha256()

    for dom, paths in domains.items():
        h = sha256()
        count = 0
        for p in paths:
            if not p.is_file() or p.name.endswith(".tmp"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            rel = f"{dom}/{p.name}"
            # Hash file identity + size + mtime_ns; for small manifests include content digest
            if p.suffix == ".json" and st.st_size <= 256 * 1024:
                content_sig = sha256(p.read_bytes()).hexdigest()[:16]
            else:
                content_sig = f"{st.st_size}:{st.st_mtime_ns}"
            line = f"{rel}|{st.st_size}|{content_sig}\n"
            h.update(line.encode("utf-8"))
            overall_hasher.update(line.encode("utf-8"))
            file_entries[rel] = dict(size=st.st_size, sig=content_sig)
            count += 1
        domain_fingerprints[dom] = h.hexdigest()[:16]
        domain_counts[dom] = count

    return dict(
        lake_digest=overall_hasher.hexdigest(),
        domain_fingerprints=domain_fingerprints,
        domain_counts=domain_counts,
        file_entries=file_entries,
    )


def create_version_tag(
    workspace_id: str,
    name: str,
    *,
    note: str = "",
    created_by: str | None = None,
) -> dict[str, Any]:
    """Freeze a named version tag capturing current PIT lake stats and file fingerprints."""
    import pit_fundamentals_lake
    import pit_lake_reference
    import pit_moneyflow_lake

    clean_name = re.sub(r"\s+", " ", str(name or "").strip())
    if not clean_name or len(clean_name) > 80:
        raise ValueError("VERSION_NAME_INVALID")

    st = pit_lake.stats()
    fund_st = pit_fundamentals_lake.status()
    mf_st = pit_moneyflow_lake.status()
    ref = pit_lake_reference.load_manifest()
    inv = _capture_inventory()

    tag_id = f"pit-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
    summary = dict(
        tag_id=tag_id,
        workspace_id=str(workspace_id),
        name=clean_name,
        note=str(note or "").strip()[:300],
        created_by=created_by,
        created_at=datetime.now(timezone.utc).isoformat(),
        lake_digest=inv["lake_digest"],
        short_digest=inv["lake_digest"][:12],
        domain_fingerprints=inv["domain_fingerprints"],
        domain_counts=inv["domain_counts"],
        coverage=dict(
            instrument_count=st.get("instrument_count", 0),
            tdx_day_files=st.get("tdx_day_files", 0),
            bars_earliest=st.get("tdx_earliest_date"),
            bars_latest=st.get("tdx_latest_date"),
            total_bar_rows=st.get("total_bar_rows", 0),
            valuation_days=st.get("valuation_snapshot_files", 0),
            valuation_latest=st.get("valuation_latest_date"),
            fundamental_quarters=len(fund_st.get("quarters") or []),
            fundamental_latest_disclosed=fund_st.get("max_disclosed_at"),
            moneyflow_days=mf_st.get("moneyflow_days", 0),
            margin_days=mf_st.get("margin_days", 0),
            reference_built_at=(ref or {}).get("built_at"),
            total_bytes=st.get("total_bytes", 0),
        ),
    )

    detail = dict(summary, file_entries=inv["file_entries"])
    pit_lake._atomic_write_bytes(
        versions_dir() / f"{tag_id}.json",
        json.dumps(detail, ensure_ascii=False).encode("utf-8"),
    )

    items = _load_index()
    items.insert(0, summary)
    _save_index(items)
    return summary


def list_version_tags(workspace_id: str, limit: int = 30) -> list[dict[str, Any]]:
    items = [t for t in _load_index() if t.get("workspace_id") == str(workspace_id)]
    return items[:max(1, min(limit, _MAX_TAGS))]


def verify_version_tag(workspace_id: str, tag_id: str) -> dict[str, Any]:
    """Compare a previously frozen version tag against the live PIT lake to detect drift."""
    path = versions_dir() / f"{tag_id}.json"
    if not path.exists():
        raise KeyError("VERSION_NOT_FOUND")
    detail = json.loads(path.read_text(encoding="utf-8"))
    if detail.get("workspace_id") != str(workspace_id):
        raise KeyError("VERSION_NOT_FOUND")

    live = _capture_inventory()
    saved_files: dict[str, dict] = detail.get("file_entries") or {}
    live_files: dict[str, dict] = live["file_entries"]

    added = sorted(set(live_files) - set(saved_files))
    removed = sorted(set(saved_files) - set(live_files))
    modified = sorted(
        k for k in (set(live_files) & set(saved_files))
        if live_files[k] != saved_files[k]
    )

    changed_domains = [
        dom for dom, fp in live["domain_fingerprints"].items()
        if (detail.get("domain_fingerprints") or {}).get(dom) != fp
    ]
    exact_match = (live["lake_digest"] == detail.get("lake_digest"))
    return dict(
        tag_id=tag_id,
        name=detail.get("name"),
        exact_match=exact_match,
        saved_digest=detail.get("lake_digest"),
        live_digest=live["lake_digest"],
        changed_domains=changed_domains,
        added_count=len(added),
        removed_count=len(removed),
        modified_count=len(modified),
        sample_added=added[:10],
        sample_removed=removed[:10],
        sample_modified=modified[:10],
        checked_at=datetime.now(timezone.utc).isoformat(),
    )


def delete_version_tag(workspace_id: str, tag_id: str) -> bool:
    items = _load_index()
    kept = [t for t in items if not (t.get("tag_id") == tag_id and t.get("workspace_id") == str(workspace_id))]
    if len(kept) == len(items):
        return False
    _save_index(kept)
    p = versions_dir() / f"{tag_id}.json"
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass
    return True
