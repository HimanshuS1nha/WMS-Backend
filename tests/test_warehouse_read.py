from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role
from warehouse.models import Location, Movement, Shuttle

from .factories import stored_pallet, unloaded_pallet

pytestmark = pytest.mark.django_db


@pytest.fixture
def pallet(tech_user):
    return stored_pallet(
        tech_user, "B2", pallet_number="PLT-0042", product_name="Blue Widgets"
    )


def read_routes(pallet):
    return [
        "/api/locations/",
        "/api/locations/B2/",
        "/api/pallets/",
        f"/api/pallets/{pallet.pk}/",
        "/api/shuttle/",
    ]


@pytest.mark.parametrize("role", Role.values)
def test_every_role_can_read(client_as, role_users, pallet, role):
    client = client_as(role_users[role])
    for url in read_routes(pallet):
        assert client.get(url).status_code == 200, url


def test_anonymous_gets_401(pallet):
    client = APIClient()
    for url in read_routes(pallet):
        assert client.get(url).status_code == 401, url


# Locations


def test_location_list_is_the_grid(client_as, tech_user, pallet):
    body = client_as(tech_user).get("/api/locations/").json()

    assert len(body) == 25
    assert [loc["code"] for loc in body[:6]] == ["A1", "B1", "C1", "D1", "E1", "A2"]
    by_code = {loc["code"]: loc for loc in body}
    assert by_code["A1"]["state"] == "transfer"
    assert by_code["A1"]["pallet"] is None
    assert by_code["C3"] == {
        "code": "C3",
        "column": "C",
        "row": 3,
        "kind": "storage",
        "state": "free",
        "pallet": None,
    }
    assert by_code["B2"]["state"] == "occupied"
    assert by_code["B2"]["pallet"] == {
        "id": pallet.pk,
        "pallet_number": "PLT-0042",
        "barcode": pallet.barcode,
        "product_name": "Blue Widgets",
        "quantity": 10,
        "loaded_at": pallet.loaded_at.isoformat().replace("+00:00", "Z"),
        "loaded_by": "tech1",
    }


def test_location_list_query_count_is_constant(
    client_as, tech_user, django_assert_max_num_queries
):
    for code in ("B1", "C2", "D3", "E4", "E5"):
        stored_pallet(tech_user, code)
    client = client_as(tech_user)
    # Token lookup, locations, stored pallets with their loader.
    with django_assert_max_num_queries(3):
        response = client.get("/api/locations/")
    assert sum(loc["state"] == "occupied" for loc in response.json()) == 5


def test_unloaded_pallet_does_not_occupy(client_as, tech_user):
    now = timezone.now()
    unloaded_pallet(tech_user, now - timedelta(hours=1), now)
    body = client_as(tech_user).get("/api/locations/").json()
    assert all(loc["pallet"] is None for loc in body)


def test_location_detail_accepts_lower_case(client_as, tech_user, pallet):
    response = client_as(tech_user).get("/api/locations/b2/")
    assert response.status_code == 200
    assert response.json()["pallet"]["id"] == pallet.pk


@pytest.mark.parametrize("code", ["F1", "A6", "A0", "ZZ"])
def test_unknown_location_is_404(client_as, tech_user, code):
    response = client_as(tech_user).get(f"/api/locations/{code}/")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


# Pallets


@pytest.fixture
def history(tech_user, pallet):
    now = timezone.now()
    gone = unloaded_pallet(
        tech_user,
        now - timedelta(days=2),
        now - timedelta(days=1),
        pallet_number="PLT-0007",
        product_name="Red Bolts",
        unloaded_by=tech_user,
    )
    return {"stored": pallet, "gone": gone}


def test_pallet_list_newest_first(client_as, tech_user, history):
    body = client_as(tech_user).get("/api/pallets/").json()
    assert body["count"] == 2
    assert [p["pallet_number"] for p in body["results"]] == ["PLT-0042", "PLT-0007"]
    gone = body["results"][1]
    assert gone["status"] == "unloaded"
    assert gone["location"] is None
    assert gone["unloaded_by"] == "tech1"
    stored = body["results"][0]
    assert stored["location"] == "B2"
    assert stored["unloaded_by"] is None


@pytest.mark.parametrize(
    ("status", "expected"), [("stored", ["PLT-0042"]), ("unloaded", ["PLT-0007"])]
)
def test_pallet_status_filter(client_as, tech_user, history, status, expected):
    body = client_as(tech_user).get("/api/pallets/", {"status": status}).json()
    assert [p["pallet_number"] for p in body["results"]] == expected


def test_pallet_status_filter_rejects_unknown(client_as, tech_user):
    response = client_as(tech_user).get("/api/pallets/", {"status": "lost"})
    assert response.status_code == 400
    assert "status" in response.json()["fields"]


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("plt-0042", ["PLT-0042"]),
        ("bolts", ["PLT-0007"]),
        ("BC", ["PLT-0042", "PLT-0007"]),
        ("nothing-matches", []),
    ],
)
def test_pallet_search(client_as, tech_user, history, search, expected):
    body = client_as(tech_user).get("/api/pallets/", {"search": search}).json()
    assert [p["pallet_number"] for p in body["results"]] == expected


def test_pallet_detail_includes_movements(client_as, tech_user, pallet):
    location = Location.objects.get(code="B2")
    Movement.objects.create(
        kind="load", pallet=pallet, location=location, performed_by=tech_user
    )
    body = client_as(tech_user).get(f"/api/pallets/{pallet.pk}/").json()
    assert body["pallet_number"] == "PLT-0042"
    assert len(body["movements"]) == 1
    assert body["movements"][0]["kind"] == "load"
    assert body["movements"][0]["location"] == "B2"
    assert body["movements"][0]["performed_by"] == "tech1"


def test_unknown_pallet_is_404(client_as, tech_user):
    assert client_as(tech_user).get("/api/pallets/999999/").status_code == 404


# Shuttle


def test_shuttle(client_as, tech_user):
    body = client_as(tech_user).get("/api/shuttle/").json()
    assert body["identifier"] == "SH-01"
    assert body["status"] == "idle"
    assert body["battery_percent"] == 87
    assert body["last_operation_at"] is None


def test_shuttle_missing_is_404(client_as, tech_user):
    Shuttle.objects.all().delete()
    assert client_as(tech_user).get("/api/shuttle/").status_code == 404
