from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role
from warehouse.dashboard import build_dashboard
from warehouse.models import Location, Movement

from .factories import stored_pallet, unloaded_pallet

pytestmark = pytest.mark.django_db

DASHBOARD = "/api/dashboard/"
IST = ZoneInfo("Asia/Kolkata")  # UTC+05:30, no DST
NOW = datetime(2026, 3, 10, 12, 0, tzinfo=IST)


def ist(day, hour, minute=0):
    return datetime(2026, 3, day, hour, minute, tzinfo=IST)


@pytest.fixture
def lifecycles(tech_user):
    """Hand-built pallets. Comments give the end-of-day (IST) days each one counts on."""
    stored_pallet(tech_user, "B1", loaded_at=ist(3, 10))  # every day
    unloaded_pallet(tech_user, ist(5, 9), ist(7, 15))  # 5, 6
    # Crosses midnight in IST but not in UTC (18:00 to 19:00 UTC on the 6th).
    unloaded_pallet(tech_user, ist(6, 23, 30), ist(7, 0, 30))  # 6
    unloaded_pallet(tech_user, ist(8, 10), ist(8, 18))  # never
    stored_pallet(tech_user, "C1", loaded_at=ist(9, 8))  # 9, 10
    stored_pallet(tech_user, "D1", loaded_at=ist(10, 9))  # today only
    # Unloaded exactly at midnight: still there at the end of the 4th.
    unloaded_pallet(tech_user, ist(4, 10), ist(5, 0))  # 4


def history(dashboard):
    return [(point["date"], point["occupied"]) for point in dashboard["history"]]


def test_history_matches_end_of_day_definition(settings, lifecycles):
    settings.WAREHOUSE_TIME_ZONE = "Asia/Kolkata"

    dashboard = build_dashboard(now=NOW)

    assert history(dashboard) == [
        (date(2026, 3, 4), 2),
        (date(2026, 3, 5), 2),
        (date(2026, 3, 6), 3),
        (date(2026, 3, 7), 1),
        (date(2026, 3, 8), 1),
        (date(2026, 3, 9), 2),
        (date(2026, 3, 10), 3),
    ]
    assert all(p["free"] == 24 - p["occupied"] for p in dashboard["history"])


def test_today_equals_the_live_count(settings, lifecycles):
    settings.WAREHOUSE_TIME_ZONE = "Asia/Kolkata"

    dashboard = build_dashboard(now=NOW)

    today = dashboard["history"][-1]
    assert today["date"] == date(2026, 3, 10)
    assert today["occupied"] == dashboard["current"]["occupied"] == 3
    assert dashboard["current"] == {
        "occupied": 3,
        "free": 21,
        "total": 24,
        "utilisation_percent": 12.5,
    }


def test_days_follow_the_warehouse_time_zone(settings, lifecycles):
    settings.WAREHOUSE_TIME_ZONE = "UTC"
    utc_now = NOW.astimezone(ZoneInfo("UTC"))

    points = dict(history(build_dashboard(now=utc_now)))

    # The 23:30 to 00:30 IST pallet sits inside 6 March UTC, so it no longer counts.
    assert points[date(2026, 3, 6)] == 2


def test_empty_warehouse(db):
    dashboard = build_dashboard()
    assert dashboard["current"] == {
        "occupied": 0,
        "free": 24,
        "total": 24,
        "utilisation_percent": 0.0,
    }
    assert [p["occupied"] for p in dashboard["history"]] == [0] * 7
    assert dashboard["oldest_pallets"] == []
    assert dashboard["products"] == []
    assert dashboard["recent_movements"] == []


def test_breakdowns(tech_user):
    for code in ("B1", "B2", "C2", "E5"):
        stored_pallet(tech_user, code)

    dashboard = build_dashboard()

    columns = {c["column"]: c for c in dashboard["by_column"]}
    assert list(columns) == ["A", "B", "C", "D", "E"]
    assert columns["A"] == {"column": "A", "occupied": 0, "free": 4, "total": 4}
    assert columns["B"] == {"column": "B", "occupied": 2, "free": 3, "total": 5}
    rows = {r["row"]: r for r in dashboard["by_row"]}
    assert rows[1] == {"row": 1, "occupied": 1, "free": 3, "total": 4}
    assert rows[2] == {"row": 2, "occupied": 2, "free": 3, "total": 5}
    assert sum(c["total"] for c in dashboard["by_column"]) == 24
    assert sum(r["occupied"] for r in dashboard["by_row"]) == 4


def test_oldest_pallets(tech_user):
    now = timezone.now()
    codes = ["B1", "B2", "B3", "B4", "B5", "C1"]
    for hours, code in enumerate(codes):
        stored_pallet(tech_user, code, loaded_at=now - timedelta(hours=10 - hours))
    unloaded_pallet(tech_user, now - timedelta(days=30), now - timedelta(days=29))

    oldest = build_dashboard(now=now)["oldest_pallets"]

    assert [p["location"] for p in oldest] == codes[:5]
    assert oldest[0]["dwell_seconds"] == 10 * 3600


def test_products(tech_user):
    now = timezone.now()
    stored_pallet(tech_user, "B1", product_name="Bolts", quantity=5)
    stored_pallet(tech_user, "B2", product_name="Bolts", quantity=7)
    stored_pallet(tech_user, "B3", product_name="Nuts", quantity=20)
    unloaded_pallet(
        tech_user, now - timedelta(hours=2), now, product_name="Nuts", quantity=99
    )

    assert build_dashboard()["products"] == [
        {"product_name": "Nuts", "pallets": 1, "quantity": 20},
        {"product_name": "Bolts", "pallets": 2, "quantity": 12},
    ]


def test_recent_movements_are_the_last_ten(tech_user):
    pallet = stored_pallet(tech_user, "B2")
    location = Location.objects.get(code="B2")
    now = timezone.now()
    created = [
        Movement.objects.create(
            kind="load",
            pallet=pallet,
            location=location,
            performed_by=tech_user,
            created_at=now - timedelta(minutes=n),
        )
        for n in range(12)
    ]

    recent = build_dashboard()["recent_movements"]

    assert [m["id"] for m in recent] == [m.pk for m in created[:10]]
    assert recent[0]["performed_by"] == "tech1"


# Endpoint


@pytest.mark.parametrize("role", [Role.AUDITOR, Role.ADMIN])
def test_auditor_and_admin_get_the_dashboard(client_as, role_users, tech_user, role):
    stored_pallet(tech_user, "B2")
    response = client_as(role_users[role]).get(DASHBOARD)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "generated_at",
        "time_zone",
        "current",
        "history",
        "by_column",
        "by_row",
        "oldest_pallets",
        "products",
        "recent_movements",
    }
    assert len(body["history"]) == 7
    assert body["history"][-1]["occupied"] == body["current"]["occupied"] == 1
    assert (
        body["history"][-1]["date"]
        == timezone.localdate(timezone=ZoneInfo(body["time_zone"])).isoformat()
    )


def test_live_operations_show_up_at_once(client_as, tech_user, auditor_user):
    tech = client_as(tech_user)
    tech.post(
        "/api/pallets/load/",
        {
            "pallet_number": "PLT-1",
            "barcode": "BC-0001",
            "product_name": "Nuts",
            "quantity": 3,
            "destination": "C3",
        },
        format="json",
    )
    body = client_as(auditor_user).get(DASHBOARD).json()
    assert body["current"]["occupied"] == 1
    assert body["history"][-1]["occupied"] == 1
    assert body["recent_movements"][0]["location"] == "C3"


def test_technician_gets_403(client_as, tech_user):
    assert client_as(tech_user).get(DASHBOARD).status_code == 403


def test_anonymous_gets_401():
    assert APIClient().get(DASHBOARD).status_code == 401


def test_query_count_is_constant(
    client_as, auditor_user, tech_user, django_assert_max_num_queries
):
    for code in ("B1", "B2", "C2", "E5"):
        stored_pallet(tech_user, code)
    client = client_as(auditor_user)
    with django_assert_max_num_queries(8):
        client.get(DASHBOARD)
