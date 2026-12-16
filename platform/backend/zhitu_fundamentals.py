"""Bounded Zhitu point-in-time fundamentals provider. No retries or redirects.

Statement endpoints (income/balance/cashflow) carry `jzrq` (report period) and
`plrq` (disclosure date); `plrq` is the point-in-time availability boundary.
The `cwzb` indicator endpoint carries only `date` (report period), so its
disclosure timestamp must be inferred from the matching statement `plrq`.

Code inputs use the suffixed A-share form used everywhere else (e.g. "000001.SZ");
the provider strips the suffix for the `hs/fin/*` and `hs/gs/*` routes.
"""
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener

import snapshots

STATEMENT_KINDS = ("income", "balance", "cashflow")
INDICATOR_KIND = "cwzb"
MAX_BYTES = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample("ONLINE_REDIRECT")


def request(path, token):
    url = f"https://api.zhituapi.com{path}?{urlencode(dict(token=token))}"
    try:
        with build_opener(NoRedirect()).open(
                Request(url, headers={"Accept": "application/json"}), timeout=20) as response:
            raw = response.read(MAX_BYTES + 1)
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    if len(raw) > MAX_BYTES or token.lower().encode() in raw.lower():
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None
    if token.lower() in json.dumps(payload, ensure_ascii=False).lower():
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    # Preserve credential-checked responses locally so failures can be replayed offline.
    root = Path(os.environ.get("QUANTAI_ONLINE_CAPTURE_ROOT", str(snapshots.BASE / "zhitu-online-captures")))
    root.mkdir(parents=True, exist_ok=True)
    digest = sha256(raw).hexdigest()
    (root / (digest + ".json")).write_bytes(raw)
    return payload, digest


def _bare_symbol(code):
    _, _, symbol = snapshots.zhitu_identity(code)
    return symbol


def _parse_date(value, code):
    if not isinstance(value, str):
        raise snapshots.InvalidSample(code)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise snapshots.InvalidSample(code) from None


def _normalize_statement(payload, kind):
    if not isinstance(payload, list) or not payload:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    rows = []
    seen = set()
    for row in payload:
        if not isinstance(row, dict):
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        report = _parse_date(row.get("jzrq"), "ONLINE_REPORT_PERIOD_INVALID")
        disclosed = _parse_date(row.get("plrq"), "ONLINE_DISCLOSURE_DATE_INVALID")
        if disclosed < report:
            raise snapshots.InvalidSample("ONLINE_DISCLOSURE_BEFORE_REPORT")
        key = (report, disclosed)
        if key in seen:
            raise snapshots.InvalidSample("ONLINE_DUPLICATE_REPORT")
        seen.add(key)
        rows.append(dict(kind=kind, report_period=report.isoformat(),
                         disclosed_at=disclosed.isoformat(), **row))
    rows.sort(key=lambda r: (r["report_period"], r["disclosed_at"]))
    return rows


def _normalize_indicators(payload):
    if not isinstance(payload, list) or not payload:
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    rows = []
    seen = set()
    for row in payload:
        if not isinstance(row, dict):
            raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
        report = _parse_date(row.get("date"), "ONLINE_REPORT_PERIOD_INVALID")
        if report in seen:
            raise snapshots.InvalidSample("ONLINE_DUPLICATE_REPORT")
        seen.add(report)
        rows.append(dict(kind=INDICATOR_KIND, report_period=report.isoformat(),
                         disclosed_at=None, **row))
    rows.sort(key=lambda r: r["report_period"])
    return rows


def statements(code, token, reserve):
    """Fetch income/balance/cashflow for one security; return point-in-time rows."""
    bare = _bare_symbol(code)
    out = {}
    for kind in STATEMENT_KINDS:
        reserve()
        payload, _ = request(f"/hs/fin/{kind}/{bare}", token)
        out[kind] = _normalize_statement(payload, kind)
    return out


def indicators(code, token, reserve):
    """Fetch cwzb financial indicators; disclosure date inferred from statements."""
    bare = _bare_symbol(code)
    reserve()
    payload, _ = request(f"/hs/gs/cwzb/{bare}", token)
    return _normalize_indicators(payload)
