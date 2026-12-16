"""Bounded Zhitu fundamentals probe: confirm disclosure-date (plrq) availability.

Token: ZHITU_API_TOKEN environment variable or platform/.env.local.
Run: python experiments/m0/zhitu_fundamentals_probe.py
No retries, redirects, bulk queries, model calls or trading operations.
Reports only response shape and date-field presence, never values.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

PLATFORM = Path(__file__).resolve().parents[2]
BASE_URL = "https://api.zhituapi.com"
MAX_BYTES = 4 * 1024 * 1024

ENDPOINTS = [
    ("/hs/gs/cwzb/000001", "financial_indicators"),
    ("/hs/fin/income/000001", "income_statement"),
    ("/hs/fin/balance/000001", "balance_sheet"),
]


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


def request_json(path: str, token: str):
    url = BASE_URL + path + "?" + urlencode({"token": token})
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
    if token.lower().encode() in raw.lower():
        raise ProbeError("CREDENTIAL_ECHO_REJECTED")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProbeError("INVALID_JSON") from None
    if isinstance(data, dict) and any(key in data for key in ("code", "error")):
        code = str(data.get("code", ""))
        match = re.match(r"^(401|402|404|429)\b", str(data.get("error", "")))
        if code not in ("401", "402", "404", "429"):
            code = match[1] if match else ""
        if code in ("401", "402", "404", "429"):
            raise ProbeError("PROVIDER_" + code)
        raise ProbeError("PROVIDER_ERROR_ENVELOPE")
    return data


def summarize(data):
    if isinstance(data, list):
        first = data[0] if data and isinstance(data[0], dict) else {}
        date_keys = [key for key in ("plrq", "jzrq", "rq", "date", "t") if key in first]
        return {"shape": "list", "rows": len(data),
                "date_fields_present": date_keys,
                "sample_date_values": {key: first.get(key) for key in date_keys}}
    if isinstance(data, dict):
        return {"shape": "dict", "keys": sorted(data.keys())[:20]}
    return {"shape": type(data).__name__}


def run():
    token = load_token()
    out = {}
    for path, name in ENDPOINTS:
        try:
            out[name] = {"path": path, "status": "ok", **summarize(request_json(path, token))}
        except ProbeError as error:
            out[name] = {"path": path, "status": "failed", "code": str(error)}
    return out


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False, indent=2))
    except ProbeError as error:
        print(json.dumps({"status": "failed", "code": str(error)}, ensure_ascii=False))
        sys.exit(1)
    except Exception:
        print(json.dumps({"status": "failed", "code": "UNEXPECTED_FAILURE"}))
        sys.exit(1)
