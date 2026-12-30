"""Server-side verification of real PIT market-data provenance.

Request counts, cache-hit counts and client-declared labels are recorded for
audit but never accepted as proof that the bars are real.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path

import real_bars

ARCHIVE_SHA256 = "55981433ae81ae4528c138d6987d6d36f8c194abe45a66ab0f309d679c530712"
CHANNELS = ("online_capture", "cache", "archive")


def archive_digest(path: Path | None = None) -> str:
    target = Path(path) if path else real_bars.FIXTURE
    return sha256(target.read_bytes()).hexdigest()


def _bar_key(bar: dict) -> tuple:
    return (bar.get("instrument") or bar.get("instrument_id"), str(bar.get("date"))[:10])


def _ohlcv(bar: dict) -> tuple:
    volume = bar.get("volume_shares", bar.get("volume"))
    return (float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"]), float(volume))


def _archive_index(archive: dict) -> tuple[dict, dict]:
    bars = {(r["instrument"], r["date"]): r for item in archive["instruments"].values() for r in item["bars"]}
    factors = {k: v["factors"] for k, v in archive["instruments"].items()}
    return bars, factors


def _match_archive(dataset: dict, archive: dict) -> list[str]:
    reasons = []
    saved, factors = _archive_index(archive)
    universe = list(dataset.get("universe") or [])
    for bar in dataset.get("bars") or []:
        recorded = saved.get(_bar_key(bar))
        if not recorded or _ohlcv(bar) != _ohlcv(recorded):
            reasons.append("ARCHIVE_BAR_MISMATCH")
            break
    manifest_factors = (dataset.get("manifest") or {}).get("adjust_factors")
    expected = {k: factors[k] for k in universe if k in factors}
    if manifest_factors != expected:
        reasons.append("UNVERIFIED_OFFLINE_ADJUSTMENTS")
    if any(inst not in factors for inst in universe):
        reasons.append("ARCHIVE_UNIVERSE_MISMATCH")
    return reasons


def _file_hashes_ok(dataset: dict) -> list[str]:
    manifest = dataset.get("manifest") or {}
    files = manifest.get("files") or {}
    if not files.get("bars", {}).get("sha256"):
        return ["SOURCE_PROOF_MISSING"]
    return []


def _capture(dataset: dict) -> dict:
    return ((dataset.get("manifest") or {}).get("provenance") or {}).get("capture") or {}


def verify(dataset: dict, *, workspace_id=None, expected_workspace=None, config_label: str | None = None) -> dict:
    """Return a verification record. `config_label` is ignored for the conclusion."""
    del config_label  # formal vs test configs must not change the conclusion
    reasons = []
    if expected_workspace is not None and workspace_id is not None and str(workspace_id) != str(expected_workspace):
        reasons.append("CROSS_WORKSPACE_REFERENCE")
    manifest = dataset.get("manifest") or {}
    capture = _capture(dataset)
    bars = dataset.get("bars") or []
    if manifest.get("synthetic") or not bars:
        reasons.append("REAL_PIT_SOURCE_REQUIRED")
    if manifest.get("price_source") != "tencent_public_scraped" or not manifest.get("backtest_allowed"):
        reasons.append("REAL_PIT_SOURCE_REQUIRED")
    reasons.extend(_file_hashes_ok(dataset))

    archive = real_bars.load()
    digest = archive_digest()
    archive_ok = digest == ARCHIVE_SHA256
    if not archive_ok:
        reasons.append("ARCHIVE_MANIFEST_MISMATCH")

    requests_used = capture.get("requests_used") or 0
    cache_hits = capture.get("cache_hits") or 0
    archive_reasons = _match_archive(dataset, archive) if archive_ok else ["ARCHIVE_MANIFEST_MISMATCH"]
    matches_archive = not archive_reasons
    has_capture_proof = bool(capture.get("content_sha256") and capture.get("provider")
                             and capture.get("captured_at") and capture.get("original_ids"))

    channel = None
    if matches_archive and requests_used == 0 and not cache_hits:
        channel = "archive"
    elif cache_hits and requests_used == 0:
        channel = "cache"
        lineage = capture.get("cache_lineage") or {}
        if not has_capture_proof or not lineage.get("original_capture_sha256") or not lineage.get("captured_at"):
            reasons.append("CACHE_LINEAGE_MISSING")
    elif has_capture_proof and requests_used > 0:
        channel = "online_capture"
        bars_digest = sha256(json.dumps(
            [dict(instrument=_bar_key(b)[0], date=_bar_key(b)[1], ohlcv=_ohlcv(b)) for b in bars],
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        if capture.get("bars_sha256") and capture["bars_sha256"] != bars_digest:
            reasons.append("CAPTURE_CONTENT_MISMATCH")
        files_sha = ((manifest.get("files") or {}).get("bars") or {}).get("sha256")
        if files_sha and capture.get("content_sha256") and capture["content_sha256"] != files_sha:
            reasons.append("CAPTURE_CONTENT_MISMATCH")
    else:
        # Counts alone never pass.
        if requests_used or cache_hits:
            reasons.append("SOURCE_PROOF_MISSING")
        reasons.extend(archive_reasons or ["SOURCE_PROOF_MISSING"])

    if channel == "archive":
        reasons.extend(archive_reasons)

    dates = sorted({str(b.get("date"))[:10] for b in bars}) if bars else []
    verified = not reasons and channel in CHANNELS
    record = dict(
        verified=verified,
        channel=channel,
        provider=manifest.get("price_source") or capture.get("provider"),
        original_ids=sorted(dataset.get("universe") or []),
        captured_at=capture.get("captured_at") or archive.get("recorded_at"),
        start_date=manifest.get("start_date") or (dates[0] if dates else None),
        end_date=manifest.get("end_date") or (dates[-1] if dates else None),
        available_at_policy="bar_close_asia_shanghai",
        version=(dataset.get("manifest") or {}).get("files", {}).get("bars", {}).get("sha256"),
        content_sha256=sha256(json.dumps(
            [dict(instrument=_bar_key(b)[0], date=_bar_key(b)[1], **{k: b.get(k) for k in ("open", "high", "low", "close")})
             for b in bars],
            sort_keys=True, separators=(",", ":"), default=str,
        ).encode()).hexdigest() if bars else None,
        adjust_basis=manifest.get("price_basis"),
        archive_sha256=digest,
        request_counts_are_not_proof=True,
        recorded_requests_used=requests_used,
        recorded_cache_hits=cache_hits,
        reasons=sorted(set(reasons)),
        client_declared_verified_ignored=True,
    )
    return record


def require(dataset: dict, **kwargs) -> dict:
    record = verify(dataset, **kwargs)
    if not record["verified"]:
        code = record["reasons"][0] if record["reasons"] else "REAL_PIT_SOURCE_REQUIRED"
        raise ValueError(code)
    return record


def price_source_label(record: dict) -> str:
    if record.get("channel") == "archive":
        return "recorded_tencent"
    if record.get("channel") == "cache":
        return "tencent_cache"
    return "tencent_public_scraped"


def inventory_unverified(rows: list[dict]) -> list[dict]:
    """Read-only inventory helper: keep original content, explain isolation."""
    isolated = []
    for row in rows:
        record = row.get("verification") or verify(row.get("dataset") or {})
        if not record.get("verified"):
            isolated.append(dict(
                id=row.get("id"),
                name=row.get("name"),
                isolated=True,
                reasons=record.get("reasons") or ["SOURCE_PROOF_MISSING"],
                original_preserved=True,
            ))
    return isolated


def env_independent_conclusion(dataset: dict) -> dict:
    formal = verify(dataset, config_label=os.environ.get("QUANTAI_ENV", "formal"))
    test = verify(dataset, config_label="test")
    keys = ("verified", "channel", "content_sha256", "archive_sha256", "reasons")
    return dict(same=all(formal[k] == test[k] for k in keys), formal=formal, test=test)
