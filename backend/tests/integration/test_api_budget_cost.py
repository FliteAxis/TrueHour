"""Integration tests for POST /api/user/budget-cards/calculate-cost."""

from decimal import Decimal
from unittest.mock import AsyncMock, patch

URL = "/api/user/budget-cards/calculate-cost"


def _aircraft(**overrides):
    """Aircraft row as returned by SELECT * — nullable columns are present with value None."""
    row = {
        "id": 1,
        "tail_number": "N12345",
        "hourly_rate_wet": None,
        "hourly_rate_dry": Decimal("120.00"),
        "fuel_burn_rate": None,
        "fuel_price_per_gallon": None,
    }
    row.update(overrides)
    return row


def _post(client, aircraft, rate_type="dry"):
    with (
        patch("app.postgres_database.postgres_db.get_aircraft_by_id", AsyncMock(return_value=aircraft)),
        patch("app.postgres_database.postgres_db.get_user_settings", AsyncMock(return_value={})),
    ):
        return client.post(URL, params={"aircraft_id": 1, "hours": 2, "rate_type": rate_type})


def test_dry_rate_with_null_fuel_fields_does_not_500(client):
    """Regression: NULL fuel columns made float(None) raise and the endpoint return 500."""
    response = _post(client, _aircraft())
    assert response.status_code == 200
    data = response.json()
    assert data["fuel_burn_rate"] == 0
    assert data["fuel_price_per_gallon"] == 0
    assert data["fuel_cost_per_hour"] == 0
    assert data["total_cost"] == 240.0
    assert "None" not in data["calculation"]


def test_dry_rate_with_only_one_fuel_field_set(client):
    """Burn rate without a fuel price contributes no fuel cost and never renders 'None'."""
    response = _post(client, _aircraft(fuel_burn_rate=Decimal("8.5")))
    assert response.status_code == 200
    data = response.json()
    assert data["fuel_cost_per_hour"] == 0
    assert data["total_cost"] == 240.0
    assert "None" not in data["calculation"]


def test_dry_rate_with_fuel_data_includes_fuel_cost(client):
    """Fuel burn x price is added to the dry rate."""
    response = _post(client, _aircraft(fuel_burn_rate=Decimal("8.00"), fuel_price_per_gallon=Decimal("6.00")))
    assert response.status_code == 200
    data = response.json()
    assert data["fuel_cost_per_hour"] == 48.0
    assert data["aircraft_total_rate"] == 168.0
    assert data["total_cost"] == 336.0
