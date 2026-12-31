"""Check the deployment templates with synthetic inputs, without starting services."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(directory: Path, filename: str) -> list[str]:
    shutil.copy(ROOT / "infrastructure" / filename, directory)
    for custom in (False, True):
        override = "postgresql://synthetic:fixture@db:5432/test" if custom else ""
        (directory / ".env").write_text(f"DATABASE_URL={override}\n")
        data = subprocess.check_output(
            ["docker", "compose", "-f", filename, "config", "--format", "json"],
            cwd=directory,
            env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]},
        )
        services = json.loads(data)["services"]
        expected = override or "postgresql://truehour:truehour@db:5432/truehour"
        assert services["api"]["environment"]["DATABASE_URL"] == expected
        assert "DATABASE_URL" not in services["frontend"].get("environment", {})
        db = services["db"]
        assert db["environment"]["PGDATA"] == "/var/lib/postgresql/data"
        assert any(v["target"] == db["environment"]["PGDATA"] and v["type"] == "volume" for v in db["volumes"])
        assert "/var/lib/postgresql/18/docker/PG_VERSION" in db["entrypoint"][-1]
    return db["entrypoint"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="truehour-") as tmp:
        variants = ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.ghcr-develop.yml"]
        entries = [check(Path(tmp), name) for name in variants]
        assert all(entry == entries[0] for entry in entries)
        print("All three database templates agree")
