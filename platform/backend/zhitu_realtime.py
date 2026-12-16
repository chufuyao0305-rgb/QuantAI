"""On-demand single-security Zhitu quote snapshot (D-049). No polling, retries or redirects."""
from datetime import datetime, timezone, timedelta
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener

import pit_data
import snapshots

MAX_BYTES = 64 * 1024
TZ = timezone(timedelta(hours=8))
RESTRICTIONS = ["provider_snapshot_not_proof_of_freshness", "not_point_in_time", "personal_only"]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise snapshots.InvalidSample("ONLINE_REDIRECT")


def fetch(bare, token):
    url = f"https://api.zhituapi.com/hs/real/ssjy/{bare}?{urlencode(dict(token=token))}"
    try:
        with build_opener(NoRedirect()).open(Request(url, headers={"Accept": "application/json"}),
                                             timeout=10) as response:
            raw = response.read(MAX_BYTES + 1)
    except snapshots.InvalidSample:
        raise
    except Exception:
        raise snapshots.InvalidSample("ONLINE_NETWORK_FAILED") from None
    if len(raw) > MAX_BYTES or token.lower().encode() in raw.lower():
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED")
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError):
        raise snapshots.InvalidSample("ONLINE_RESPONSE_REJECTED") from None


def volume_shares(values):
    """Infer the provider volume unit from turnover / price; observed as 10,000 lots."""
    if values["v"] <= 0 or values["cje"] <= 0 or values["l"] <= 0:
        return None, "unknown"
    for unit, multiplier in (("ten_thousand_lots", 1_000_000), ("lot_100_shares", 100)):
        average = values["cje"] / (values["v"] * multiplier)
        if values["l"] * 0.98 <= average <= values["h"] * 1.02:
            return int(round(values["v"] * multiplier)), unit
    return None, "unknown"


def normalize(payload, provider_code):
    if isinstance(payload, list) and len(payload) == 1:
        payload = payload[0]
    if not isinstance(payload, dict):
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    values = {}
    for field in ("p", "o", "h", "l", "yc", "v", "cje"):
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
        values[field] = float(value)
    if values["yc"] <= 0:
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    # A suspended or pre-open security reports zero price and OHLC.
    trading = values["p"] > 0
    if trading and not (values["l"] <= values["p"] <= values["h"] and values["l"] <= values["o"] <= values["h"]):
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    stamp = payload.get("t")
    if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", stamp):
        raise snapshots.InvalidSample("REALTIME_SCHEMA_INVALID")
    as_of = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
    price = values["p"] if trading else None
    volume, unit = volume_shares(values)
    return dict(provider_code=provider_code, source_id="zhitu", currency="CNY", trading=trading,
                price=price, open=values["o"] or None, high=values["h"] or None, low=values["l"] or None,
                previous_close=values["yc"],
                change=round(price - values["yc"], 4) if trading else None,
                change_pct=round((price / values["yc"] - 1) * 100, 4) if trading else None,
                volume_shares=volume, provider_volume_unit=unit, amount_cny=values["cje"],
                as_of=as_of.isoformat(), timestamp_basis="provider_local_time_assumed_Asia/Shanghai",
                retrieved_at=datetime.now(timezone.utc).isoformat(), restrictions=RESTRICTIONS)


def quote(provider_code, token=None):
    _, _, bare = snapshots.zhitu_identity(provider_code)
    return normalize(fetch(bare, token or pit_data.load_token()), provider_code)
