from datetime import date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import market_reference as ref
from test_identity import client, sign_in, engine
from test_snapshots import execute


def test_historical_identity(client):
    space, _ = sign_in(client)
    first, last = date(2020,1,1), date(2020,12,31)
    new, end = date(2021,1,1), date(2021,12,31)
    with engine.begin() as db:
        ref.register(db, space, "A", "001", "fixture", "001.A", first, last, "delisted")
        ref.register(db, space, "A", "001", "fixture", "001.A", new, end, "sample")
        ref.register(db, space, "B", "001", "fixture", "001.B", new, end, "sample")
        old = ref.resolve(db, space, "fixture", "001.A", last)
        active = ref.resolve(db, space, "fixture", "001.A", new)
        other = ref.resolve(db, space, "fixture", "001.B", new)
        assert None not in (old, active, other) and len({old, active, other}) == 3
        assert ref.resolve(db, space, "fixture", "001.A", date(2022,1,1)) is None
    with pytest.raises(IntegrityError), engine.begin() as db:
        ref.register(db, space, "C", "002", "fixture", "001.A", last, end, "sample")
    with pytest.raises(IntegrityError), engine.begin() as db:
        ref.register(db, space, "A", "001", "fixture", "clone", last, end, "sample")
    url = "/api/v1/instruments?query=001"
    assert len(client.get(url).json()["data"]["items"]) == 2
    matches = client.get(url+"&market=A&include_delisted=true&trade_date=2020-12-31").json()["data"]["items"]
    assert len(matches) == 1 and matches[0]["instrument_id"] == str(old)
    assert client.get("/api/v1/instruments/"+str(old)).json()["data"]["status"] == "delisted"


def test_snapshot_calendar(client, monkeypatch, tmp_path):
    import snapshots
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    space, _ = sign_in(client)
    task = execute(client, space)
    item = client.get("/api/v1/snapshots/"+task["result"]["snapshot_id"]).json()["data"]
    instrument = "/api/v1/instruments/" + item["instrument_id"]
    with engine.begin() as db:
        db.execute(text("DELETE FROM snapshot_reference WHERE snapshot_id=:id"), dict(id=item["id"]))
    assert execute(client, space)["result"]["snapshot_id"] == item["id"]
    rebound = client.get("/api/v1/snapshots/"+item["id"]).json()["data"]
    for key in ("instrument_id", "alias_id", "calendar_version_id"):
        assert rebound[key] == item[key]
    assert client.get(instrument).json()["data"]["mappings"][0]["provider_symbol"] == "SYNTH_01"
    url = "/api/v1/calendars/" + item["calendar_version_id"]
    def instant(timestamp):
        return client.get(url, params={"as_of": timestamp}).json()["data"]["instant"]
    assert instant("2024-01-01T16:30:00Z")["trade_date"] == "2024-01-02"
    for day, hour, expected in [(1,"01:30",False),(2,"01:30",True),(2,"03:30",False),
                                (2,"05:00",True),(2,"07:00",False),(3,"05:00",False),
                                (5,"01:30",False),(6,"01:30",None)]:
        assert instant(f"2024-01-{day:02d}T{hour}:00Z")["in_session"] is expected
    assert client.get(url+"?as_of=2024-01-02T09:30:00").status_code == 422
    assert client.get(url+"?start_date=2024-01-03&end_date=2024-01-02").status_code == 422
    assert len(client.get(url+"?start_date=2024-01-03&end_date=2024-01-03").json()["data"]["sessions"]) == 1
    with engine.begin() as db:
        revision = [ref.session("2024-01-02", "temporary_closure")]
        v = ref.calendar(db, space, "SYNTH", "fixture", revision)
        assert v == ref.calendar(db, space, "SYNTH", "fixture", revision)
        assert str(v) != item["calendar_version_id"]
        assert ref.at_instant(db, space, v, datetime.fromisoformat("2024-01-02T01:30:00+00:00"))["in_session"] is False
    assert instant("2024-01-02T01:30:00Z")["in_session"] is True
    sign_in(client)
    assert client.get(url).status_code == client.get(instrument).status_code == 404


def test_segment_rejection():
    with pytest.raises(ValueError):
        ref.session("2024-01-01","regular",[("10:00","11:00"),("10:30","12:00")])
    with pytest.raises(ValueError):
        ref.session("2024-01-01","holiday",[("10:00","11:00")])
