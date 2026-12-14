"""Bounded Zhitu data-source experiment, separate from the prototype UI.

Token: ZHITU_API_TOKEN environment variable or platform/.env.local.
Run: python experiments/m0/zhitu_probe.py
No retries, redirects, bulk queries, model calls or trading operations.
"""
from __future__ import annotations

from datetime import datetime, timezone
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import HTTPRedirectHandler, Request, build_opener


PLATFORM = Path(__file__).resolve().parents[2]
BASE_URL = "https://api.zhituapi.com"
MAX_BYTES = 4 * 1024 * 1024
HISTORY_WINDOW = {"st": "20250609", "et": "20250618"}


class ProbeError(Exception):
    """Only stable, credential-free codes may leave the client."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProbeError("REDIRECT_BLOCKED")


def load_token() -> str:
    token = os.environ.get("ZHITU_API_TOKEN", "").strip()
    if not token:
        path = PLATFORM / ".env.local"
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip() == "ZHITU_API_TOKEN":
                    token = value.strip().strip("\"'")
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", token):
        raise ProbeError("TOKEN_MISSING_OR_INVALID_FORMAT")
    return token


def request_json(path: str, token: str) -> tuple[object, bytes]:
    history = path in ("/hs/history/000001.SZ/d/n", "/hs/history/000001.SZ/d/br")
    if not history and path != "/hs/list/all" and not re.fullmatch(r"/hs/real/ssjy/\d{6}(?:\.(SH|SZ))?", path):
        raise ProbeError("ENDPOINT_NOT_ALLOWED")
    query = {"token": token, **(HISTORY_WINDOW if history else {})}
    url = BASE_URL + path + "?" + urlencode(query)
    try:
        with build_opener(NoRedirect()).open(
            Request(url, headers={"Accept": "application/json", "User-Agent": "QuantAI-M0/0.1"}),
            timeout=20,
        ) as response:
            raw = response.read(MAX_BYTES + 1)
    except HTTPError as error:
        raise ProbeError(f"HTTP_{error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ProbeError("NETWORK_UNAVAILABLE") from None
    if len(raw) > MAX_BYTES:
        raise ProbeError("RESPONSE_TOO_LARGE")
    # Do not persist an error response that echoes credentials.
    if token.lower().encode() in raw.lower() or quote(token).lower().encode() in raw.lower():
        raise ProbeError("CREDENTIAL_ECHO_REJECTED")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProbeError("INVALID_JSON") from None
    if isinstance(data, dict) and any(key in data for key in ("code", "error")):
        code = str(data.get('code', ''))
        if code not in ('401', '402', '404', '429'):
            match = re.match(r'^(401|402|404|429)\b', str(data.get('error', '')))
            code = match[1] if match else ''
        if code in ('401', '402', '404', '429'):
            raise ProbeError('PROVIDER_' + code)
        raise ProbeError("PROVIDER_ERROR_ENVELOPE")
    return data, raw


def instruments(data: object) -> list[dict]:
    if not isinstance(data, list) or not data:
        raise ProbeError("INSTRUMENTS_EMPTY_OR_INVALID")
    result = []
    seen = set()
    for row in data:
        if not isinstance(row, dict):
            raise ProbeError("INSTRUMENT_INVALID")
        code, exchange, name = row.get("dm"), row.get("jys"), row.get("mc")
        if not isinstance(code, str) or not isinstance(exchange, str):
            raise ProbeError("INSTRUMENT_SCHEMA_INVALID")
        exchange = exchange.upper()
        match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ))?", code.upper())
        if not match or exchange not in ("SH", "SZ") or (match[2] and match[2] != exchange) or not isinstance(name, str) or not name.strip():
            raise ProbeError("INSTRUMENT_SCHEMA_INVALID")
        code = match[1]
        provider_code = code + "." + exchange.upper()
        if provider_code in seen:
            raise ProbeError("DUPLICATE_INSTRUMENT")
        seen.add(provider_code)
        result.append({"instrument_id": f"CN:{exchange.upper()}:{code}",
                       "provider_code": provider_code, "name": name, "market": "CN"})
    return result


def normalize_quote(data: object, instrument: dict) -> dict:
    # Accept a single-record list as well as the documented object.
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    if not isinstance(data, dict):
        raise ProbeError("QUOTE_SCHEMA_INVALID")
    values = {}
    for field in ("p", "o", "h", "l", "yc", "v", "cje"):
        value = data.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ProbeError("QUOTE_NUMBER_INVALID")
        values[field] = value
    if values["p"] <= 0 or values["yc"] <= 0:
        raise ProbeError("QUOTE_NO_VALID_PRICE")
    if not values["l"] <= values["p"] <= values["h"] or not values["l"] <= values["o"] <= values["h"]:
        raise ProbeError("QUOTE_OHLC_INVALID")
    try:
        timestamp = datetime.strptime(data["t"], "%Y-%m-%d %H:%M:%S")
    except (KeyError, TypeError, ValueError):
        raise ProbeError("QUOTE_TIMESTAMP_INVALID") from None
    return {"instrument_id": instrument["instrument_id"], "provider_code": instrument["provider_code"],
            "source": "zhitu", "is_demo": False, "currency": "CNY", "price": values["p"],
            "open": values["o"], "high": values["h"], "low": values["l"], "previous_close": values["yc"],
            "volume_shares": values["v"] * 100, "provider_volume_unit": "lot_100_shares",
            "amount_cny": values["cje"], "as_of": timestamp.isoformat() + "+08:00",
            "timestamp_basis": "provider_local_time_assumed_Asia/Shanghai",
            "restrictions": ["Snapshot only; not proof of real-time freshness", "No historical/PIT/adjustment validation"]}


def run(cached_listing: Path | None = None) -> dict:
    token = load_token()
    if cached_listing:
        list_raw = cached_listing.read_bytes()
        if len(list_raw) > MAX_BYTES or token.lower().encode() in list_raw.lower():
            raise ProbeError("CACHE_INVALID")
        listing = json.loads(list_raw)
    else:
        listing, list_raw = request_json("/hs/list/all", token)
    rows = instruments(listing)
    selected = next((row for row in rows if row["provider_code"] == "000001.SZ"), rows[0])
    # The real/ssjy route takes the bare six-digit code; history routes use suffixes.
    path = "/hs/real/ssjy/" + selected["provider_code"].split('.')[0]
    quote_data, quote_raw = request_json(path, token)
    normalized = normalize_quote(quote_data, selected)
    fetched_at = datetime.now(timezone.utc)
    destination = PLATFORM / ".tmp" / "zhitu" / fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(parents=True, exist_ok=False)
    for name, raw in (("instruments.raw.json", list_raw), ("quote.raw.json", quote_raw)):
        (destination / name).write_bytes(raw)
    (destination / "quote.normalized.json").write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {"source": "zhitu", "fetched_at": fetched_at.isoformat(), "request_count": 1 if cached_listing else 2,
                "listing_from_cache": cached_listing is not None,
                "instrument_count": len(rows), "quote_instrument": selected["provider_code"],
                "provider_as_of": normalized["as_of"], "endpoints": ["/hs/list/all", path],
                "sha256": {"instruments.raw.json": hashlib.sha256(list_raw).hexdigest(),
                           "quote.raw.json": hashlib.sha256(quote_raw).hexdigest()},
                "strict_backtest_ready": False}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {**manifest, "artifact_directory": str(destination.relative_to(PLATFORM))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instruments-cache', type=Path, help='Reuse a previously fetched raw listing without another list request')
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.instruments_cache), ensure_ascii=False, indent=2))
    except ProbeError as error:
        print(json.dumps({"status": "failed", "code": str(error)}))
        sys.exit(1)
    except Exception:
        # Tracebacks can expose credential-bearing request objects. No raw error output.
        print(json.dumps({"status": "failed", "code": "UNEXPECTED_FAILURE"}))
        sys.exit(1)
