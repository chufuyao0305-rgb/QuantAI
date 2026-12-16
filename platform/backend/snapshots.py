"""Allowlisted local sample inputs. No user-controlled paths or remote calls."""
from datetime import date, datetime
from hashlib import sha256
import json
import math
import os
import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
import market_reference

BASE = Path(__file__).resolve().parents[1] / ".tmp"
SOURCE_VERSION = "bd7bf3eef9e5c1a3ddc3789eb185cca2f62831dd6994b0a1790ef7c10e4407d2"
SOURCE = BASE / "zhitu-history" / "snapshots" / SOURCE_VERSION
MANIFEST_HASH = "fcc313de51b929f389fae563891c35a911a169e89f80ff266fce5f683b005b8f"
ROOT = Path(os.environ.get("QUANTAI_ARTIFACT_ROOT", BASE / "m1-artifacts"))
MAX_HISTORY_DAYS = 366
DEFAULT_ZHITU_CODE = "000001.SZ"
ZHITU_CODE_PATTERN = r"^(?:(?:60|68)[0-9]{4}[.]SH|(?:00|30)[0-9]{4}[.]SZ)$"


def zhitu_identity(code):
    if not re.fullmatch(ZHITU_CODE_PATTERN, code):
        raise InvalidSample("INVALID_ZHITU_SYMBOL")
    symbol, market = code.split(".")
    return f"CN:{market}:{symbol}", {"SH": "XSHG", "SZ": "XSHE"}[market], symbol


class InvalidSample(ValueError):
    def __init__(self, code, row=None, fields=()):
        super().__init__(code)
        self.diagnostic = dict(row=row, fields=list(fields))


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def fixture():
    import pyarrow as pa
    import pyarrow.parquet as pq
    rows = []
    for day in (2, 3, 4):
        row = dict(instrument_id="SYNTH_01", market_instrument_id="SYNTH_01",
                   date=datetime(2024, 1, day), source_volume=100, volume_shares=100, amount_cny=1000)
        for basis in ("raw", "br"):
            for field, price in dict(open=10, high=11, low=9, close=10, previous_close=10).items():
                row[f"{basis}_{field}"] = price
        rows.append(row)
    output = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), output)
    return output.getvalue().to_pybytes()


def validate(data, symbol, scale, expected):
    try:
        return _validate(data, symbol, scale, expected)
    except (KeyError, TypeError, AttributeError, OverflowError):
        raise InvalidSample("INVALID_BAR_SCHEMA") from None


def _validate(data, symbol, scale, expected):
    import pyarrow as pa
    import pyarrow.parquet as pq
    if scale not in (1, 100) or isinstance(scale, bool):
        raise InvalidSample("UNKNOWN_VOLUME_UNIT")
    rows = pq.read_table(pa.BufferReader(data), use_threads=False).to_pylist()
    if not rows:
        raise InvalidSample("EMPTY_BARS")
    required = {"date", "market_instrument_id", "volume_shares", "source_volume", "amount_cny"}
    required.update(f"{basis}_{field}" for basis in ("raw", "br")
                    for field in ("open", "high", "low", "close", "previous_close"))
    if not required.issubset(rows[0]):
        raise InvalidSample("MISSING_BAR_FIELDS", fields=sorted(required - rows[0].keys()))
    dates = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row["date"], datetime):
            raise InvalidSample("INVALID_BAR_SCHEMA", index, ("date",))
        dates.append(row["date"].date())
    if len(rows) != expected or dates != sorted(set(dates)):
        raise InvalidSample("INVALID_BARS")
    for index, row in enumerate(rows, 1):
        if row["market_instrument_id"] != symbol:
            raise InvalidSample("INVALID_BARS", index, ("market_instrument_id",))
        for basis in ("raw", "br"):
            o, h, low, c, prev = [row[f"{basis}_{field}"] for field in
                                  ("open", "high", "low", "close", "previous_close")]
            if not (all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in (o,h,low,c,prev))
                    and low <= min(o,c) <= max(o,c) <= h):
                raise InvalidSample("INVALID_BARS", index, tuple(f"{basis}_{f}" for f in ("open", "high", "low", "close", "previous_close")))
        shares = row["volume_shares"]
        if (type(row["source_volume"]) not in (int, float)
                or not math.isfinite(row["source_volume"])
                or type(row["amount_cny"]) not in (int, float)
                or not math.isfinite(row["amount_cny"])
                or type(shares) is not int or shares <= 0 or shares != row["source_volume"] * scale
                or not row["raw_low"] <= row["amount_cny"]/shares <= row["raw_high"]):
            raise InvalidSample("INVALID_VOLUME", index, ("source_volume", "volume_shares", "amount_cny", "raw_low", "raw_high"))
    return dates[0].isoformat(), dates[-1].isoformat()


def prepare(source, fixture_version="fixture-v1"):
    if source == "zhitu":
        raw = (SOURCE / "manifest.json").read_bytes()
        if digest(raw) != MANIFEST_HASH:
            raise InvalidSample("SOURCE_INVALID")
        meta = json.loads(raw)
        data = (SOURCE / "bars.parquet").read_bytes()
        if digest(data) != meta["files"]["bars.parquet"]:
            raise InvalidSample("SOURCE_INVALID")
        symbol, scale, count = "CN:SZ:000001", meta["source_to_shares_multiplier"], meta["rows"]
        restrictions = meta["restrictions"]
        provenance = dict(version=SOURCE_VERSION, capture=meta["identity"]["capture"])
    elif source == "fixture":
        data = fixture() if fixture_version == 'fixture-v1' else research_fixture()
        symbol, scale, count = "SYNTH_01", 1, 3 if fixture_version == 'fixture-v1' else 48
        restrictions, provenance = ["synthetic_only"], dict(version=fixture_version)
    else:
        raise InvalidSample("SOURCE_INVALID")
    start, end = validate(data, symbol, scale, count)
    manifest = dict(schema_version=1, source_id=source, instrument=symbol, currency="CNY",
                    price_basis=["raw","br"], volume_unit="shares", source_multiplier=scale,
                    unit_evidence="sample_inferred" if source == "zhitu" else "declared",
                    start_date=start, end_date=end, rows=count, sha256=digest(data), size_bytes=len(data),
                    provenance=provenance, restrictions=restrictions, available_at=None, backtest_allowed=False)
    return data, encode(manifest)


def files(space, artifact):
    return ROOT / str(space) / str(artifact)


def _check_zhitu_capture(manifest):
    provenance = manifest["provenance"]
    restrictions = manifest["restrictions"]
    capture = provenance["capture"]
    symbol, _, _ = zhitu_identity(capture["provider_code"])
    if (manifest["unit_evidence"] != "sample_inferred" or manifest["instrument"] != symbol
            or set(capture["responses"]) != {"n", "br"}):
        raise InvalidSample("ARTIFACT_INVALID")
    for response in capture["responses"].values():
        if (not re.fullmatch("[0-9a-f]{64}", response["sha256"])
                or datetime.fromisoformat(response["fetched_at"]).utcoffset() is None):
            raise InvalidSample("ARTIFACT_INVALID")
    if capture.get("merged") and not re.fullmatch("[0-9a-f]{64}", str(capture.get("base_sha256", ""))):
        raise InvalidSample("ARTIFACT_INVALID")
    window = capture["window"]
    # The pinned import uses the original M0 capture schema.
    if "version" in provenance:
        if (provenance["version"] != SOURCE_VERSION or manifest["rows"] != 8
                or capture["provider_code"] != DEFAULT_ZHITU_CODE
                or "no_strict_or_exploratory_execution_with_this_snapshot" not in restrictions):
            raise InvalidSample("ARTIFACT_INVALID")
        start, end = (datetime.strptime(window[key], "%Y%m%d").date() for key in ("st", "et"))
    else:
        if not {"personal_only", "volume_unit_inferred_from_this_sample", "no_backtest"}.issubset(restrictions):
            raise InvalidSample("ARTIFACT_INVALID")
        start, end = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    if not start <= date.fromisoformat(manifest["start_date"]) <= date.fromisoformat(manifest["end_date"]) <= end:
        raise InvalidSample("ARTIFACT_INVALID")
    return symbol


def _check_sample(source, raw, data):
    """Validate the M1 viewing contract independently of the stored hashes."""
    try:
        manifest = json.loads(raw)
        count = manifest["rows"]
        scale = manifest["source_multiplier"]
        restrictions = manifest["restrictions"]
        provenance = manifest["provenance"]
        if (type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
                or manifest["source_id"] != source
                or manifest["sha256"] != digest(data) or manifest["size_bytes"] != len(data)
                or manifest["price_basis"] != ["raw", "br"] or manifest["currency"] != "CNY"
                or manifest["volume_unit"] != "shares" or type(scale) is not int
                or type(count) is not int or not 1 <= count <= MAX_HISTORY_DAYS
                or manifest["available_at"] is not None or manifest["backtest_allowed"] is not False
                or not isinstance(restrictions, list) or not all(isinstance(r, str) for r in restrictions)
                or not isinstance(provenance, dict)):
            raise InvalidSample("ARTIFACT_INVALID")
        if source == "fixture":
            symbol = "SYNTH_01"
            if (count != {'fixture-v1':3,'fixture-v2':48}.get(provenance.get('version')) or scale != 1 or manifest["unit_evidence"] != "declared"
                    or restrictions != ["synthetic_only"] or provenance.get("version") not in ("fixture-v1","fixture-v2")):
                raise InvalidSample("ARTIFACT_INVALID")
        elif source == "zhitu":
            symbol = _check_zhitu_capture(manifest)
        else:
            raise InvalidSample("ARTIFACT_INVALID")
        if (manifest["instrument"] != symbol or
                validate(data, symbol, scale, count) != (manifest["start_date"], manifest["end_date"])):
            raise InvalidSample("ARTIFACT_INVALID")
        return manifest
    except (KeyError, TypeError, ValueError, OSError, OverflowError, AttributeError):
        raise InvalidSample("ARTIFACT_INVALID") from None


def verified(row):
    folder = files(row.workspace_id, row.artifact_id)
    raw = (folder / "manifest.json").read_bytes()
    data = (folder / "bars.parquet").read_bytes()
    if digest(raw) != row.version or len(data) != row.size_bytes:
        raise InvalidSample("ARTIFACT_INVALID")
    manifest = _check_sample(row.source_id, raw, data)
    if manifest["sha256"] != row.sha256:
        raise InvalidSample("ARTIFACT_INVALID")
    return manifest, data


QUERY = """SELECT s.*,a.sha256,a.size_bytes,a.task_id,h.snapshot_id IS NOT NULL AS current,
                  ref.calendar_version_id,ref.alias_id,alias.instrument_id,alias.provider_symbol,
                  alias.valid_from,alias.valid_to,i.exchange,i.local_symbol
           FROM snapshots s JOIN artifacts a ON a.id=s.artifact_id
           LEFT JOIN snapshot_reference ref ON ref.snapshot_id=s.id
           LEFT JOIN instrument_aliases alias ON alias.id=ref.alias_id
           LEFT JOIN instruments i ON i.id=alias.instrument_id AND i.workspace_id=s.workspace_id
           LEFT JOIN snapshot_heads h ON h.snapshot_id=s.id
           WHERE s.workspace_id=:space"""


def head(db, space, source):
    instrument = "CN:SZ:000001" if source == "zhitu" else "SYNTH_01"
    row = db.execute(text(QUERY + " AND s.source_id=:source AND h.instrument=:instrument"),
                     dict(space=space, source=source, instrument=instrument)).first()
    if row is None:
        return None
    return verified(row)


def publish(db, task, attempt, prepared):
    data, raw = prepared
    space, source = db.execute(text("SELECT workspace_id,source_id FROM tasks WHERE id=:id"), dict(id=task)).one()
    _check_sample(source, raw, data)
    version = digest(raw)
    params = dict(space=space, source=source, version=version)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), dict(key=f"{space}/{source}"))
    row = db.execute(text(QUERY + " AND s.source_id=:source AND s.version=:version"), params).first()
    if not row:
        artifact = uuid4()
        folder = files(space, artifact)
        folder.mkdir(parents=True, exist_ok=False)
        for name, content in (("bars.parquet", data), ("manifest.json", raw)):
            with (folder / name).open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        db.execute(text("INSERT INTO artifacts VALUES (:id,:space,:task,:n,:hash,:size)"),
                   dict(id=artifact, space=space, task=task, n=attempt, hash=digest(data), size=len(data)))
        db.execute(text("""INSERT INTO snapshots(workspace_id,source_id,version,artifact_id)
                           VALUES (:space,:source,:version,:artifact)"""), dict(**params, artifact=artifact))
        row = db.execute(text(QUERY + " AND s.artifact_id=:artifact"), dict(space=space, artifact=artifact)).one()
    manifest, content = verified(row)
    market_reference.bind(db, row, manifest, content)
    db.execute(text("""INSERT INTO snapshot_heads (workspace_id,source_id,instrument,snapshot_id)
                       VALUES (:space,:source,:instrument,:id)
                       ON CONFLICT(workspace_id,source_id,instrument) DO UPDATE SET snapshot_id=excluded.snapshot_id"""),
               dict(**params, instrument=manifest["instrument"], id=row.id))
    return dict(snapshot_id=str(row.id), version=version, rows=manifest["rows"])


def research_fixture():
    """48 deterministic weekday bars; no exchange calendar or market evidence."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import synthetic_universe
    rows=[]
    previous=None
    for bar in synthetic_universe.ohlcv():
        if bar['instrument_id'] != 'SYNTH_0':
            continue
        row=dict(instrument_id='SYNTH_01',market_instrument_id='SYNTH_01',
                 date=datetime.fromisoformat(bar['date']),source_volume=bar['volume'],
                 volume_shares=bar['volume'],amount_cny=round(bar['close']*bar['volume'],4))
        for basis in ('raw','br'):
            for field in ('open','high','low','close'):
                row[f'{basis}_{field}']=bar[field]
            row[f'{basis}_previous_close']=previous or bar['open']
        previous=bar['close']
        rows.append(row)
    output=pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows),output)
    return output.getvalue().to_pybytes()
