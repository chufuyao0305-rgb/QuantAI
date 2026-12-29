from uuid import uuid4

from sqlalchemy import text

import snapshots
from test_identity import client, engine, sign_in
from test_snapshots import execute

URL = "/api/v1/watchlists"


def create(client, name="Core"):
    response = client.post(URL, json={"name":name})
    assert response.status_code == 201
    return response.json()["data"]["id"]


def setup_group(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, "ROOT", tmp_path)
    space, other = sign_in(client)
    result = execute(client, space)["result"]
    snapshot = client.get("/api/v1/snapshots/"+result["snapshot_id"]).json()["data"]
    group = create(client)
    return space, other, snapshot, f'{URL}/{group}/items/{snapshot["instrument_id"]}'


def groups(client):
    return client.get(URL).json()["data"]["items"]


def test_membership_lifecycle(client, monkeypatch, tmp_path):
    _, _, snapshot, url = setup_group(client, monkeypatch, tmp_path)
    assert client.post(URL, json={"name":" Core "}).status_code == 409
    assert client.post(URL, json={"name":" "}).status_code == 422
    assert client.put(url, json={"note":"x"*501}).status_code == 422
    first = client.put(url, json={"note":"original"})
    assert first.status_code == 200
    assert client.put(url, json={"note":"original"}).headers["etag"] == first.headers["etag"]
    second = create(client, "Other")
    assert client.put(f'{URL}/{second}/items/{snapshot["instrument_id"]}', json={}).status_code == 200
    a,b = groups(client)
    assert len(a["items"]) == len(b["items"]) == 1
    quote = a["items"][0]["quote"]
    assert quote["close"] == "10" and quote["trade_date"] == "2024-01-04"
    assert quote["snapshot_id"] == snapshot["id"] and quote["price_basis"] == "raw"
    assert b["items"][0]["note"] == ""
    old = {"If-Match":first.headers["etag"]}
    saved = client.put(url, json={"note":"changed"}, headers=old)
    assert saved.status_code == 200 and saved.headers["etag"] != first.headers["etag"]
    assert client.put(url, json={"note":"lost update"}, headers=old).status_code == 409
    assert client.delete(url, headers=old).status_code == 409
    assert groups(client)[0]["items"][0]["note"] == "changed"
    assert client.delete(url, headers={"If-Match":saved.headers["etag"]}).status_code == 204
    assert client.delete(url).status_code == 204
    assert groups(client)[0]["items"] == []
    assert client.get("/api/v1/snapshots/"+snapshot["id"]).status_code == 200
    with engine.connect() as db:
        assert "original" not in str(db.execute(text("SELECT * FROM audit_events")).all())


def test_access(client, monkeypatch, tmp_path):
    space, other, snapshot, url = setup_group(client, monkeypatch, tmp_path)
    assert client.put(url, json={}, headers={"X-CSRF-Token":""}).status_code == 403
    assert client.delete(url, headers={"Origin":"https://invalid.example"}).status_code == 403
    assert client.put(url, json={}).status_code == 200
    assert client.post("/api/v1/auth/workspace", json={"workspace_id":other}).status_code == 200
    assert client.get(URL).status_code == 200 and client.put(url, json={}).status_code == 403
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='admin' WHERE workspace_id=:id"), dict(id=other))
    assert groups(client) == []
    assert client.put(url, json={}).status_code == 404
    assert client.put(f'{URL}/{create(client)}/items/{snapshot["instrument_id"]}', json={}).status_code == 404
    assert client.post(URL, json={"workspace_id":space,"name":"Wrong"}).status_code == 404
    sign_in(client)
    user = client.get("/api/v1/auth/me").json()["data"]["user"]["id"]
    with engine.begin() as db:
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:user,:space,'admin')"), dict(user=user, space=space))
    client.post("/api/v1/auth/workspace", json={"workspace_id":space})
    assert groups(client) == [] and client.delete(url).status_code == 404


def test_unavailable_quote(client, monkeypatch, tmp_path):
    space, _, snapshot, url = setup_group(client, monkeypatch, tmp_path)
    assert client.put(url, json={"note":"keep"}).status_code == 200
    (snapshots.files(space, snapshot["artifact_id"])/"bars.parquet").unlink()
    item = groups(client)[0]["items"][0]
    assert item["quote"] is None and item["note"] == "keep"
    assert client.put(url.rsplit("/",1)[0]+"/"+str(uuid4()), json={}).status_code == 404
