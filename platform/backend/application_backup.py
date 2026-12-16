"""Explicitly provisioned whole-application backup and new-database restore."""
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from uuid import uuid4

from sqlalchemy import text

import backup
from backup_rehearsal import docker


def settings():
    container = os.environ.get("QUANTAI_APPLICATION_BACKUP_CONTAINER", "")
    directory = os.environ.get("QUANTAI_APPLICATION_BACKUP_ROOT")
    operator = os.environ.get("QUANTAI_APPLICATION_BACKUP_OPERATOR")
    if not re.fullmatch(r"[a-f0-9]{64}", container) or not directory or not operator:
        return None
    root = Path(directory).resolve()
    artifacts = Path(os.environ["QUANTAI_ARTIFACT_ROOT"]).resolve()
    if root == artifacts or root in artifacts.parents or artifacts in root.parents:
        raise ValueError("BACKUP_STORAGE_OVERLAPS_ARTIFACTS")
    return container, root, artifacts, operator


def authorized(db, user):
    return status(db, user)["enabled"]


def status(db, user):
    """Read-only enablement for the backups page. Never returns the operator login."""
    try:
        configured_settings = settings()
    except ValueError:
        return dict(configured=False, operator_ok=False, enabled=False)
    if not configured_settings:
        return dict(configured=False, operator_ok=False, enabled=False)
    login = db.scalar(text("SELECT login FROM users WHERE id=:id"), {"id": user})
    operator_ok = login == configured_settings[3]
    return dict(configured=True, operator_ok=operator_ok, enabled=operator_ok)


def psql(container, database, query):
    return docker("exec", container, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                  "-U", "postgres", "-d", database, "-c", query).decode().strip()


def configured_source(db):
    container, root, artifacts, _ = settings()
    label = docker("inspect", "--format", '{{index .Config.Labels "quantai.application-backup"}}', container)
    if label.strip() != b"enabled":
        raise ValueError("BACKUP_TARGET_NOT_PROVISIONED")
    database = db.scalar(text("SELECT current_database()"))
    challenge = secrets.randbits(62)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": challenge})
    if psql(container, database, f"SELECT pg_try_advisory_lock({challenge})") != "f":
        raise ValueError("BACKUP_SOURCE_MISMATCH")
    return container, root, artifacts, database


def list_bundles():
    root = settings()[1]
    if not root.is_dir():
        return []
    return [{"id": path.name} for path in sorted(root.iterdir())
            if re.fullmatch(r"[a-f0-9]{32}", path.name)
            and not path.is_symlink() and not path.is_junction()
            and (path / "backup-manifest.json").is_file()]


def create(db):
    container, root, artifacts, database = configured_source(db)
    db.execute(text("SET LOCAL lock_timeout = '5s'"))
    # SHARE stops database writers while permitting pg_dump to take its snapshot.
    tables = db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).all()
    quote = db.dialect.identifier_preparer.quote
    db.execute(text("LOCK TABLE " + ", ".join("public." + quote(table) for table in tables) + " IN SHARE MODE"))
    metadata = {
        "kind": "application",
        "revision": db.scalar(text("SELECT version_num FROM alembic_version")),
        "workspace_count": db.scalar(text("SELECT count(*) FROM workspaces")),
        "task_count": db.scalar(text("SELECT count(*) FROM tasks")),
    }
    identifier = uuid4().hex

    def dump(stream):
        subprocess.run(["docker", "exec", container, "pg_dump", "-U", "postgres", "-d", database, "-Fc"],
                       stdout=stream, stderr=subprocess.PIPE, check=True, timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)

    staging = root / ("." + identifier)
    backup.create(staging, artifacts, dump, metadata=metadata)
    staging.rename(root / identifier)
    return {"id": identifier}


def restore(db, identifier):
    container, root, _, _ = configured_source(db)
    bundle = root / identifier.hex
    if bundle.is_symlink() or bundle.is_junction():
        raise ValueError("BACKUP_APPLICATION_BUNDLE_INVALID")
    manifest = backup.verify(bundle)
    metadata = manifest.get("release_metadata", {})
    if metadata.get("kind") != "application":
        raise ValueError("BACKUP_APPLICATION_BUNDLE_INVALID")
    suffix = uuid4().hex
    database = "qa_restore_" + suffix
    temporary = "/tmp/qa-application-" + suffix + ".dump"
    artifacts = root / (".restore-" + suffix)
    docker("exec", container, "createdb", "-U", "postgres", database)
    verified = False
    try:
        docker("cp", str(bundle / "database.dump"), container + ":" + temporary)
        docker("exec", container, "pg_restore", "-U", "postgres", "-d", database,
               "--exit-on-error", "--single-transaction", temporary)
        revision = psql(container, database, "SELECT version_num FROM alembic_version")
        workspace_count = int(psql(container, database, "SELECT count(*) FROM workspaces"))
        task_count = int(psql(container, database, "SELECT count(*) FROM tasks"))
        shutil.copytree(bundle / "artifacts", artifacts)
        if (revision != metadata["revision"] or workspace_count != metadata["workspace_count"]
                or task_count != metadata["task_count"]
                or backup.inventory(artifacts) != backup.inventory(bundle / "artifacts")):
            raise ValueError("BACKUP_APPLICATION_RESTORE_MISMATCH")
        artifacts.rename(root / ("restored-" + suffix))
        verified = True
        return {"database": database, "revision": revision, "workspace_count": workspace_count, "task_count": task_count}
    finally:
        commands = [["rm", "-f", temporary]]
        if not verified:
            commands.append(["dropdb", "-U", "postgres", database])
        for command in commands:
            try:
                docker("exec", container, *command)
            except (OSError, subprocess.SubprocessError):
                logging.getLogger(__name__).warning("Application backup cleanup failed for %s", database)
