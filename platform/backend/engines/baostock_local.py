"""baostock valuation history and listing/delisting dates (runs in the Qlib venv).

Public, unlicensed source (D-048/D-049). One login session per invocation, no
retries. Writes `result.json` into --output; exits non-zero with a stable code
on any provider or schema error.
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

import baostock as bs

FIELDS = "date,close,peTTM,pbMRQ,psTTM,pcfNcfTTM,turn,tradestatus,isST"
MAX_CODES = 200
MAX_ROWS = 6000


class Rejected(Exception):
    pass


def bs_code(code):
    match = re.fullmatch(r"(\d{6})\.(SH|SZ)", code)
    if not match:
        raise Rejected("BAOSTOCK_INVALID_SYMBOL")
    return f"{match[2].lower()}.{match[1]}"


def rows(result):
    if result.error_code != "0":
        raise Rejected("BAOSTOCK_QUERY_FAILED")
    out = []
    while result.next():
        out.append(dict(zip(result.fields, result.get_row_data())))
        if len(out) > MAX_ROWS:
            raise Rejected("BAOSTOCK_RESPONSE_TOO_LARGE")
    return out


def number(value):
    if value in ("", None):
        return None
    try:
        parsed = float(value)
    except ValueError:
        raise Rejected("BAOSTOCK_SCHEMA_INVALID") from None
    return parsed if math.isfinite(parsed) else None


def day(value):
    if value in ("", None):
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise Rejected("BAOSTOCK_SCHEMA_INVALID")
    return value


def fetch(codes, start, end):
    basics, valuations = {}, []
    for code in codes:
        target = bs_code(code)
        found = rows(bs.query_stock_basic(code=target))
        if len(found) != 1:
            raise Rejected("BAOSTOCK_BASIC_MISSING")
        basic = found[0]
        if basic.get("status") not in ("0", "1"):
            raise Rejected("BAOSTOCK_SCHEMA_INVALID")
        basics[code] = dict(name=basic.get("code_name") or None, ipo_date=day(basic.get("ipoDate")),
                            out_date=day(basic.get("outDate")), listed=basic["status"] == "1")
        for row in rows(bs.query_history_k_data_plus(target, FIELDS, start_date=start, end_date=end,
                                                     frequency="d", adjustflag="3")):
            if row.get("tradestatus") not in ("0", "1") or row.get("isST") not in ("0", "1"):
                raise Rejected("BAOSTOCK_SCHEMA_INVALID")
            valuations.append(dict(code=code, date=day(row["date"]), close=number(row["close"]),
                                   pe_ttm=number(row["peTTM"]), pb_mrq=number(row["pbMRQ"]),
                                   ps_ttm=number(row["psTTM"]), pcf_ncf_ttm=number(row["pcfNcfTTM"]),
                                   turnover_pct=number(row["turn"]), trading=row["tradestatus"] == "1",
                                   is_st=row["isST"] == "1"))
    return basics, valuations


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--codes", required=True)
    args = parser.parse_args()
    codes = args.codes.split(",")
    try:
        if not 0 < len(codes) <= MAX_CODES or len(set(codes)) != len(codes):
            raise Rejected("BAOSTOCK_INVALID_SYMBOL")
        day(args.start), day(args.end)
        login = bs.login()
        if login.error_code != "0":
            raise Rejected("BAOSTOCK_LOGIN_FAILED")
        try:
            basics, valuations = fetch(codes, args.start, args.end)
        finally:
            bs.logout()
    except Rejected as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception:
        print("BAOSTOCK_FAILED", file=sys.stderr)
        return 3
    result = dict(source="baostock_public", basics=basics, valuations=valuations)
    (Path(args.output) / "result.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
