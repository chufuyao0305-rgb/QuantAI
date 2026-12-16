"""Exercise real pg_dump and pg_restore on fresh, disposable resources."""
import os
from pathlib import Path
import re
import shutil
import subprocess
from uuid import uuid4

import backup


def configured_container():
    container = os.environ.get("QUANTAI_BACKUP_REHEARSAL_CONTAINER", "")
    return container if re.fullmatch(r"[a-f0-9]{64}", container) else None


def docker(*args):
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, timeout=35,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    ).stdout


def checked_container():
    container = configured_container()
    if not container or docker(
        "inspect", "--format", '{{index .Config.Labels "quantai.backup-rehearsal"}}', container
    ).strip() != b"isolated":
        raise ValueError("BACKUP_REHEARSAL_DISABLED")
    return container


def root_for(space):
    artifacts = Path(os.environ["QUANTAI_ARTIFACT_ROOT"]).resolve()
    directory = os.environ.get("QUANTAI_BACKUP_REHEARSAL_ROOT")
    root = Path(directory).resolve() if directory else artifacts.with_name(artifacts.name + "-drills")
    return root / str(space)


def cleanup(container, database, dump_path=None):
    commands = [["dropdb", "-U", "postgres", database]]
    if dump_path:
        commands.append(["rm", "-f", dump_path])
    for command in commands:
        try:
            docker("exec", container, *command)
        except (OSError, subprocess.SubprocessError):
            pass


def list_bundles(space):
    if not configured_container():
        return []
    root = root_for(space)
    return [
        {"id": path.name} for path in sorted(root.iterdir())
        if re.fullmatch(r"[a-f0-9]{32}", path.name) and not path.is_symlink()
        and not path.is_junction() and (path / "bundle" / "backup-manifest.json").is_file()
    ] if root.is_dir() else []


def create(space):
    container = checked_container()
    identifier = uuid4().hex
    database = "qa_drill_src_" + identifier
    root = root_for(space) / identifier
    artifacts = root / "source"
    artifacts.mkdir(parents=True)
    (artifacts / "probe.txt").write_text(identifier, encoding="utf-8")
    docker("exec", container, "createdb", "-U", "postgres", database)
    try:
        docker("exec", container, "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "postgres", database,
               "-c", "CREATE TABLE probe (value integer); INSERT INTO probe VALUES (42)")

        def dump(stream):
            stream.write(docker("exec", container, "pg_dump", "-U", "postgres", "-Fc", database))

        backup.create(root / "bundle", artifacts, dump)
        return {"id": identifier}
    finally:
        cleanup(container, database)


def restore(space, identifier):
    container = checked_container()
    root = root_for(space) / identifier.hex
    bundle = root / "bundle"
    if root.is_symlink() or root.is_junction() or bundle.is_symlink() or bundle.is_junction():
        raise ValueError("BACKUP_REHEARSAL_INTEGRITY")
    manifest = backup.verify(bundle)
    suffix = uuid4().hex
    database = "qa_drill_dst_" + suffix
    dump_path = "/tmp/" + suffix + ".dump"
    docker("exec", container, "createdb", "-U", "postgres", database)
    try:
        docker("cp", str(bundle / "database.dump"), container + ":" + dump_path)
        docker("exec", container, "pg_restore", "-U", "postgres", "-d", database,
               "--exit-on-error", "--single-transaction", dump_path)
        value = docker("exec", container, "psql", "-XAt", "-U", "postgres", database, "-c", "SELECT value FROM probe")
        restored_artifacts = root / ("restored-" + suffix)
        shutil.copytree(bundle / "artifacts", restored_artifacts)
        if value.strip() != b"42" or (restored_artifacts / "probe.txt").read_text(encoding="utf-8") != identifier.hex:
            raise ValueError("BACKUP_REHEARSAL_INTEGRITY")
        if backup.inventory(restored_artifacts) != backup.inventory(bundle / "artifacts"):
            raise ValueError("BACKUP_REHEARSAL_INTEGRITY")
        return {"id": identifier.hex, "files_verified": len(manifest["files"]), "rows_verified": 1}
    finally:
        cleanup(container, database, dump_path)
