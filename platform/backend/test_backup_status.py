"""List endpoints expose backup enablement without requiring a provisioned container."""
from test_identity import client, sign_in


def test_application_and_rehearsal_list_status_when_unconfigured(client, monkeypatch):
    monkeypatch.delenv("QUANTAI_APPLICATION_BACKUP_CONTAINER", raising=False)
    monkeypatch.delenv("QUANTAI_APPLICATION_BACKUP_ROOT", raising=False)
    monkeypatch.delenv("QUANTAI_APPLICATION_BACKUP_OPERATOR", raising=False)
    monkeypatch.delenv("QUANTAI_BACKUP_REHEARSAL_CONTAINER", raising=False)
    sign_in(client)

    application = client.get("/api/v1/maintenance/application-backups").json()["data"]
    assert application["enabled"] is False
    assert application["configured"] is False
    assert application["operator_ok"] is False
    assert application["items"] == []

    rehearsal = client.get("/api/v1/maintenance/backup-rehearsals").json()["data"]
    assert rehearsal["enabled"] is False
    assert rehearsal["configured"] is False
    assert rehearsal["items"] == []
