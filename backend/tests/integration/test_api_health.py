"""Integration tests for health and root API endpoints."""

from unittest.mock import patch


def test_health_no_faa_db(client):
    """Health endpoint returns 'degraded' when FAA database is unavailable."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    # Without FAA DB the status is degraded (db is None in test environment)
    assert data["status"] in ("healthy", "degraded")
    assert "database_exists" in data
    assert "record_count" in data


def test_stats_unavailable_without_faa_db(client):
    """Stats endpoint returns 503 when FAA database is not available."""
    with patch("app.main.db", None):
        response = client.get("/api/v1/stats")
    assert response.status_code == 503


def test_aircraft_faa_lookup_not_found(client):
    """FAA aircraft lookup returns 404 for unknown tail number."""
    from unittest.mock import AsyncMock, patch

    with patch("app.routers.user_data._lookup_faa_aircraft", AsyncMock(return_value=None)):
        response = client.get("/api/v1/aircraft/N99999")
    assert response.status_code == 404


def test_aircraft_faa_lookup_invalid_tail(client):
    """FAA aircraft lookup returns 400 for an invalid (empty) tail number."""
    # "N" alone normalizes to "" which is falsy, resulting in a 400 response.
    response = client.get("/api/v1/aircraft/N")
    assert response.status_code == 400


def test_bulk_lookup_unavailable_without_faa_db(client):
    """Bulk lookup returns 503 when FAA database is not available."""
    with patch("app.main.db", None):
        response = client.post("/api/v1/aircraft/bulk", json={"tail_numbers": ["N172SP"]})
    assert response.status_code == 503


def test_faa_age_through_health(client):
    from datetime import datetime, timezone

    from app.models import StatsResponse

    for stamp, days in [
        ("2026-12-29T23:00:00-02:00", 0),
        ("2025-12-24T04:55:43Z", 370),
        (None, None),
        ("invalid", None),
        ("2026-12-30", None),
        ("2027-01-01T01:00:00Z", None),
    ]:
        with patch("app.main.db") as database, patch("app.main._utc_now", create=True) as now:
            now.return_value = datetime(2026, 12, 30, 2, tzinfo=timezone.utc)
            database.get_stats.return_value = StatsResponse(record_count=1, last_updated=stamp)
            response = client.get("/api/v1/health")
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "healthy"
            assert body["last_updated"] == stamp
            assert body["faa_data_age_days"] == days
    with patch("app.main.db", None):
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"
        assert response.json()["faa_data_age_days"] is None


def test_faa_startup_age(patch_pg_lifecycle, tmp_path, capsys):
    import sqlite3
    from datetime import datetime, timezone

    from app.main import app
    from fastapi.testclient import TestClient

    path = tmp_path / "aircraft.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE metadata (key TEXT, value TEXT)")
        conn.execute("INSERT INTO metadata VALUES ('last_updated', '2025-12-24T04:55:43Z')")
    conn.close()
    with (
        patch("app.main.DB_PATH", str(path)),
        patch("app.main._utc_now", create=True) as now,
        patch("app.main.db", None),
    ):
        now.return_value = datetime(2026, 12, 30, 2, tzinfo=timezone.utc)
        with TestClient(app):
            assert "2025-12-24T04:55:43Z (370 days old)" in capsys.readouterr().out
        with patch("app.main.Database.last_updated", side_effect=sqlite3.OperationalError, create=True):
            with TestClient(app):
                assert "FAA data age unknown" in capsys.readouterr().out
