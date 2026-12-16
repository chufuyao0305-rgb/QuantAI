"""M1 daily data boundary. Synthetic rows and an in-memory mapping table only."""
from datetime import date, timedelta
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text

import market_reference
import snapshots
import zhitu_online


def sample(monkeypatch, corrupt=None):
    monkeypatch.setenv("ZHITU_API_TOKEN", "offline-only")
    start = date(2026, 12, 1)
    calls = []

    def fetch(basis, *_):
        rows = [dict(t=(start + timedelta(days=i)).isoformat(), sf=0,
                     o=10, h=11, l=9, c=10, pc=10, v=100, a=1000) for i in range(10)]
        if basis == "br" and corrupt:
            rows[0].update(corrupt)
        return rows[::-1], snapshots.digest(snapshots.encode(rows))

    prepared = zhitu_online.prepare(start, start + timedelta(days=13), lambda: calls.append(1), fetch)
    assert len(calls) == 2
    return prepared


@pytest.mark.parametrize("bad", [{"v": 99}, {"a": 999}, {"o": 12}, {"l": 11}])
def test_reject_bad_day_even_outside_retained_eight(monkeypatch, bad):
    with pytest.raises(snapshots.InvalidSample, match="ONLINE_ALIGNMENT_FAILED|ONLINE_RESPONSE_REJECTED"):
        sample(monkeypatch, bad)


def store(tmp_path, monkeypatch, data, raw):
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    row = SimpleNamespace(workspace_id="w", artifact_id="a", source_id=json.loads(raw)["source_id"],
                          version=snapshots.digest(raw), sha256=snapshots.digest(data), size_bytes=len(data))
    folder = snapshots.files(row.workspace_id, row.artifact_id)
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_bytes(raw)
    (folder / "bars.parquet").write_bytes(data)
    return row


@pytest.mark.parametrize("change", [
    {"backtest_allowed": True}, {"backtest_allowed": 0}, {"available_at": "2026-12-01"},
    {"restrictions": []}, {"unit_evidence": "declared"}, {"instrument": "SYNTH_01"},
    {"start_date": "2026-12-02"}, {"rows": 7}, {"source_multiplier": 100}, {"size_bytes": 1},
    {"provenance": {}}, {"price_basis": ["raw"]},
])
def test_matching_hashes_do_not_override_sample_contract(tmp_path, monkeypatch, change):
    data, raw = sample(monkeypatch)
    row = store(tmp_path, monkeypatch, data, snapshots.encode({**json.loads(raw), **change}))
    with pytest.raises(snapshots.InvalidSample, match="ARTIFACT_INVALID"):
        snapshots.verified(row)


@pytest.mark.parametrize("source", ["fixture", "zhitu"])
def test_view_only_roundtrip(tmp_path, monkeypatch, source):
    data, raw = sample(monkeypatch) if source == "zhitu" else snapshots.prepare(source)
    row = store(tmp_path, monkeypatch, data, raw)
    manifest, content = snapshots.verified(row)
    assert content == data and manifest["backtest_allowed"] is False
    assert manifest["available_at"] is None
    if source == "zhitu":
        assert (manifest["rows"], manifest["start_date"], manifest["end_date"]) == (
            8, "2026-12-03", "2026-12-10")


@pytest.fixture
def mappings():
    # Only the identity mapping queries are exercised here. PostgreSQL exclusion
    # constraints and locking require the separate integration suite.
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def bind_dates(conn, cursor, statement, parameters, context, executemany):
        # Python 3.12 deprecated the implicit SQLite date adapter.
        return statement, tuple(v.isoformat() if isinstance(v, date) else v for v in parameters)

    with engine.begin() as db:
        db.execute(text("""CREATE TABLE instruments(id INTEGER PRIMARY KEY, workspace_id, exchange,
            local_symbol, asset_type, currency, valid_from DATE, valid_to DATE, status)"""))
        db.execute(text("""CREATE TABLE instrument_aliases(id INTEGER PRIMARY KEY, workspace_id,
            instrument_id, provider, provider_symbol, valid_from DATE, valid_to DATE)"""))
        yield db
    engine.dispose()


def bind_window(db, first, last, space="w"):
    return market_reference.register(db, space, "XSHE", "000001", "zhitu", "000001.SZ",
                                     date(2026, 12, first), date(2026, 12, last), "unknown")


def test_rolling_sample_windows_preserve_alias_and_watchlist_identity(mappings):
    db = mappings
    alias = bind_window(db, 3, 10)
    original = market_reference.resolve(db, "w", "zhitu", "000001.SZ", date(2026, 12, 3))
    assert original is not None
    assert bind_window(db, 5, 12) == bind_window(db, 1, 6) == bind_window(db, 3, 10) == alias
    assert bind_window(db, 1, 12, "other") != alias
    for day in (1, 3, 10, 12):
        assert market_reference.resolve(db, "w", "zhitu", "000001.SZ", date(2026, 12, day)) == original
    assert market_reference.resolve(db, "w", "zhitu", "000001.SZ", date(2026, 12, 13)) is None


def test_no_automatic_bridge_across_distinct_identities(mappings):
    assert bind_window(mappings, 1, 5) != bind_window(mappings, 10, 15)
    with pytest.raises(ValueError):
        bind_window(mappings, 4, 12)
    assert market_reference.resolve(mappings, "w", "zhitu", "000001.SZ", date(2026, 12, 7)) is None


def test_bad_manifest_rejected_before_artifact_or_head_write(mappings, monkeypatch, tmp_path):
    mappings.execute(text("CREATE TABLE tasks(id INTEGER, workspace_id, source_id)"))
    mappings.execute(text("INSERT INTO tasks VALUES (1,'w','zhitu')"))
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    data, raw = sample(monkeypatch)
    forged = snapshots.encode({**json.loads(raw), "backtest_allowed": True})
    with pytest.raises(snapshots.InvalidSample, match="ARTIFACT_INVALID"):
        snapshots.publish(mappings, 1, 1, (data, forged))
    assert not list(tmp_path.iterdir())


def test_pinned_import_keeps_legacy_restrictions(tmp_path, monkeypatch):
    data, raw = sample(monkeypatch)
    manifest = json.loads(raw)
    manifest["provenance"]["version"] = snapshots.SOURCE_VERSION
    manifest["provenance"]["capture"]["window"] = {"st": "20261201", "et": "20261214"}
    manifest["restrictions"] = ["no_strict_or_exploratory_execution_with_this_snapshot"]
    row = store(tmp_path, monkeypatch, data, snapshots.encode(manifest))
    assert snapshots.verified(row)[0]["restrictions"] == manifest["restrictions"]


@pytest.mark.parametrize("field", ["window", "basis", "sha256", "fetched_at"])
def test_invalid_capture_cannot_be_displayed(tmp_path, monkeypatch, field):
    data, raw = sample(monkeypatch)
    manifest = json.loads(raw)
    capture = manifest["provenance"]["capture"]
    if field == "window":
        capture["window"]["end"] = "2026-12-09"
    elif field == "basis":
        del capture["responses"]["br"]
    elif field == "sha256":
        capture["responses"]["n"]["sha256"] = "bad"
    else:
        capture["responses"]["br"]["fetched_at"] = "2026-12-10T15:01:00"
    row = store(tmp_path, monkeypatch, data, snapshots.encode(manifest))
    with pytest.raises(snapshots.InvalidSample, match="ARTIFACT_INVALID"):
        snapshots.verified(row)


def test_corrupt_payload_rejected_even_if_checksums_updated(tmp_path, monkeypatch):
    data, raw = sample(monkeypatch)
    damaged = data[:-20]
    manifest = dict(json.loads(raw), size_bytes=len(damaged), sha256=snapshots.digest(damaged))
    row = store(tmp_path, monkeypatch, damaged, snapshots.encode(manifest))
    with pytest.raises(snapshots.InvalidSample, match="ARTIFACT_INVALID"):
        snapshots.verified(row)


def _window_rows(start, count):
    return [dict(t=(start + timedelta(days=i)).isoformat(), sf=0,
                 o=10, h=11, l=9, c=10, pc=10, v=100, a=1000) for i in range(count)]


def test_online_incremental_merge_units(monkeypatch):
    monkeypatch.setenv("ZHITU_API_TOKEN", "offline-only")

    def fetch(basis, start, end, token):
        return _window_rows(start, 3), snapshots.digest(snapshots.encode([]))

    first_data, first_raw = zhitu_online.prepare(date(2026, 12, 1), date(2026, 12, 3), lambda: None, fetch)
    first = json.loads(first_raw)
    assert first["rows"] == 3 and first["source_multiplier"] == 1

    second_data, second_raw = zhitu_online.prepare(
        date(2026, 12, 4), date(2026, 12, 6), lambda: None, fetch, existing=(first, first_data))
    second = json.loads(second_raw)
    assert second["rows"] == 6
    assert second["start_date"] == "2026-12-01" and second["end_date"] == "2026-12-06"
    assert second["provenance"]["capture"]["merged"] is True
    assert second["provenance"]["capture"]["base_sha256"] == first["sha256"]


def test_online_merge_overlap_reuses_existing_rows(monkeypatch):
    monkeypatch.setenv("ZHITU_API_TOKEN", "offline-only")

    def fetch(basis, start, end, token):
        return _window_rows(start, 3), snapshots.digest(snapshots.encode([]))

    first_data, first_raw = zhitu_online.prepare(date(2026, 12, 1), date(2026, 12, 3), lambda: None, fetch)
    first = json.loads(first_raw)
    # Overlapping window keeps the union of unique dates, no duplicates.
    _, merged_raw = zhitu_online.prepare(
        date(2026, 12, 3), date(2026, 12, 5), lambda: None, fetch, existing=(first, first_data))
    merged = json.loads(merged_raw)
    assert merged["rows"] == 5
    assert merged["start_date"] == "2026-12-01" and merged["end_date"] == "2026-12-05"


def test_online_merge_unit_mismatch_rejected(monkeypatch):
    monkeypatch.setenv("ZHITU_API_TOKEN", "offline-only")

    def fetch1(basis, start, end, token):
        return _window_rows(start, 1), snapshots.digest(snapshots.encode([]))

    def fetch100(basis, start, end, token):
        return [dict(t=start.isoformat(), sf=0, o=10, h=11, l=9, c=10, pc=10, v=100, a=100000)], "h" * 64

    first_data, first_raw = zhitu_online.prepare(date(2026, 12, 1), date(2026, 12, 1), lambda: None, fetch1)
    first = json.loads(first_raw)
    assert first["source_multiplier"] == 1
    with pytest.raises(snapshots.InvalidSample, match="ONLINE_UNIT_MISMATCH"):
        zhitu_online.prepare(date(2026, 12, 2), date(2026, 12, 2), lambda: None, fetch100,
                             existing=(first, first_data))
