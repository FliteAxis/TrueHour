"""Check the deployment templates with synthetic inputs, without starting services."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok: bool) -> None:
    if not ok:
        raise RuntimeError("Compose or database recovery check failed")


def check(directory: Path, filename: str) -> list[str]:
    shutil.copy(ROOT / "infrastructure" / filename, directory)
    entries = []
    for custom in (False, True):
        override = "postgresql://synthetic:fixture@db:5432/test" if custom else ""
        settings = "POSTGRES_USER=synthetic\nPOSTGRES_PASSWORD=fixture\nPOSTGRES_DB=test\n" if custom else ""
        (directory / ".env").write_text(f"DATABASE_URL={override}\n{settings}")
        data = subprocess.check_output(
            ["docker", "compose", "-f", filename, "config", "--format", "json"],
            cwd=directory,
            env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]},
        )
        services = json.loads(data)["services"]
        expected = override or "postgresql://truehour:truehour@db:5432/truehour"
        require(services["api"]["environment"]["DATABASE_URL"] == expected)
        private = {"DATABASE_URL", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"}
        require(private.isdisjoint(services["frontend"].get("environment", {})))
        credentials = ("synthetic", "fixture", "test") if custom else ("truehour",) * 3
        keys = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")
        require(tuple(services["db"]["environment"][key] for key in keys) == credentials)
        db = services["db"]
        require(db["environment"]["PGDATA"] == "/var/lib/postgresql/data")
        require(any(v["target"] == db["environment"]["PGDATA"] and v["type"] == "volume" for v in db["volumes"]))
        require("/var/lib/postgresql/18/docker/PG_VERSION" in db["entrypoint"][-1])
        entries.append(db["entrypoint"])
    require(entries[0] == entries[1])
    return entries[0]


def docker(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.check_output(["docker", *args], input=data, timeout=120)


def rehearse(entry: list[str]) -> None:
    """No host mounts, published ports, external network or production credentials."""
    image = "postgres:18-alpine"
    name = "truehour-check-" + uuid.uuid4().hex
    old, new = name + "-old", name + "-new"
    root = "/var/lib/postgresql"
    child = f"{new}:{root}/data"
    containers = []
    volumes = []

    def start(label: str, mounts: list[str], guarded: bool, initialize: bool = False) -> str:
        ident = name + "-" + label
        command = ["run", "-d", "--name", ident, "--network=none", "-e", "POSTGRES_HOST_AUTH_METHOD=trust"]
        for mount in mounts:
            command.extend(["-v", mount])
        if label == "legacy":
            command.extend(["-e", f"PGDATA={root}/data"])
        if initialize:
            command.extend(["-e", "TRUEHOUR_INIT=new"])
        if guarded:
            command.extend(["-e", f"PGDATA={root}/data", "--entrypoint", entry[0], image, *entry[1:]])
        else:
            command.append(image)
        docker(*command)
        containers.append(ident)
        return ident

    def wait_ready(ident: str) -> None:
        for _ in range(60):
            if (
                subprocess.run(
                    ["docker", "exec", ident, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                    stdout=subprocess.DEVNULL,
                    check=False,
                    timeout=10,
                ).returncode
                == 0
            ):
                return
            time.sleep(0.5)
        raise RuntimeError("PostgreSQL failed to start")

    def query(ident: str, sql: str) -> bytes:
        return docker("exec", ident, "psql", "-U", "postgres", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql).strip()

    try:
        for volume in (old, new, name + "-existing"):
            docker("volume", "create", volume)
            volumes.append(volume)
        existing = f"{name}-existing:{root}/data"
        legacy = start("legacy", [existing], False)
        wait_ready(legacy)
        query(legacy, "CREATE TABLE preserve_me(id integer)")
        docker("stop", legacy)
        upgraded = start("upgraded", [existing], True)
        wait_ready(upgraded)
        require(query(upgraded, "SELECT to_regclass('preserve_me') IS NOT NULL") == b"t")
        docker("stop", upgraded)
        source = start("original", [f"{old}:{root}"], False)
        wait_ready(source)
        query(
            source,
            "CREATE TABLE flights(id serial PRIMARY KEY, minutes integer); INSERT INTO flights(minutes) VALUES (117),(67)",
        )
        check = "SELECT count(*),sum(minutes) FROM flights"
        require(query(source, check) == b"2|184")
        dump = docker("exec", source, "pg_dump", "-U", "postgres", "-Fc", "postgres")
        docker("stop", source)
        blocked = start("visible", [f"{old}:{root}", child], True, initialize=True)
        require(docker("wait", blocked).strip() == b"1")
        require(
            b"Previous PostgreSQL 18 cluster detected"
            in subprocess.check_output(["docker", "logs", blocked], stderr=subprocess.STDOUT, timeout=10)
        )
        # A detached old volume cannot be detected. Restore to a fresh target.
        detached = start("detached", [child], True)
        require(docker("wait", detached).strip() == b"1")
        require(
            b"Empty database volume"
            in subprocess.check_output(["docker", "logs", detached], stderr=subprocess.STDOUT, timeout=10)
        )
        initial = start("initialize", [child], True, initialize=True)
        require(docker("wait", initial).strip() == b"0")
        again = start("repeat", [child], True, initialize=True)
        require(docker("wait", again).strip() == b"1")
        target = start("restore", [child], True)
        wait_ready(target)
        require(query(target, "SELECT to_regclass('flights') IS NULL") == b"t")
        docker(
            "exec",
            "-i",
            target,
            "pg_restore",
            "-U",
            "postgres",
            "--no-owner",
            "--exit-on-error",
            "-d",
            "postgres",
            data=dump,
        )
        require(query(target, check) == b"2|184")
        docker("stop", target)
        docker("start", source)
        wait_ready(source)
        require(query(source, check) == b"2|184")
    finally:
        for ident in reversed(containers):
            docker("container", "rm", "--force", "--volumes", ident)
        for volume in volumes:
            docker("volume", "rm", volume)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="truehour-") as tmp:
        variants = ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.ghcr-develop.yml"]
        entries = [check(Path(tmp), name) for name in variants]
        require(all(entry == entries[0] for entry in entries))
        rehearse(entries[0])
        print("Compose configuration, legacy volume detection, restore and rollback passed")
