from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Role
from warehouse.models import Location, Movement

from .factories import stored_pallet

pytestmark = pytest.mark.django_db

MOVEMENTS = "/api/movements/"


@pytest.fixture
def log(tech_user):
    """Three movements a minute apart, created out of order."""
    now = timezone.now()
    pallet = stored_pallet(tech_user, "B2", pallet_number="PLT-0042")
    location = Location.objects.get(code="B2")

    def move(kind, minutes_ago):
        return Movement.objects.create(
            kind=kind,
            pallet=pallet,
            location=location,
            performed_by=tech_user,
            created_at=now - timedelta(minutes=minutes_ago),
        )

    middle = move("unload", 2)
    newest = move("load", 1)
    oldest = move("load", 3)
    return [newest, middle, oldest]


@pytest.mark.parametrize("role", [Role.AUDITOR, Role.ADMIN])
def test_auditor_and_admin_can_read(client_as, role_users, log, role):
    response = client_as(role_users[role]).get(MOVEMENTS)
    assert response.status_code == 200
    assert response.json()["count"] == 3


def test_technician_gets_403(client_as, tech_user):
    assert client_as(tech_user).get(MOVEMENTS).status_code == 403


def test_anonymous_gets_401():
    assert APIClient().get(MOVEMENTS).status_code == 401


def test_newest_first_with_pallet_and_author(client_as, auditor_user, log):
    results = client_as(auditor_user).get(MOVEMENTS).json()["results"]
    assert [m["id"] for m in results] == [m.pk for m in log]
    first = results[0]
    assert first["kind"] == "load"
    assert first["location"] == "B2"
    assert first["performed_by"] == "tech1"
    assert first["pallet"] == {
        "id": log[0].pallet_id,
        "pallet_number": "PLT-0042",
        "product_name": "Widgets",
        "quantity": 10,
    }


def test_same_timestamp_ties_break_newest_id_first(client_as, auditor_user, tech_user):
    pallet = stored_pallet(tech_user, "B2")
    at = timezone.now()
    ids = [
        Movement.objects.create(
            kind="load",
            pallet=pallet,
            location=pallet.location,
            performed_by=tech_user,
            created_at=at,
        ).pk
        for _ in range(3)
    ]
    results = client_as(auditor_user).get(MOVEMENTS).json()["results"]
    assert [m["id"] for m in results] == sorted(ids, reverse=True)


def test_kind_filter(client_as, auditor_user, log):
    results = (
        client_as(auditor_user).get(MOVEMENTS, {"kind": "unload"}).json()["results"]
    )
    assert [m["id"] for m in results] == [log[1].pk]
    response = client_as(auditor_user).get(MOVEMENTS, {"kind": "move"})
    assert response.status_code == 400
    assert "kind" in response.json()["fields"]


def test_operations_are_logged(client_as, tech_user, auditor_user):
    tech = client_as(tech_user)
    loaded = tech.post(
        "/api/pallets/load/",
        {
            "pallet_number": "PLT-1",
            "barcode": "BC-0001",
            "product_name": "Nuts",
            "quantity": 3,
            "destination": "C3",
        },
        format="json",
    ).json()
    tech.post(
        "/api/locations/C3/unload/",
        {"pallet_id": loaded["pallet"]["id"]},
        format="json",
    )

    results = client_as(auditor_user).get(MOVEMENTS).json()["results"]
    assert [(m["kind"], m["location"]) for m in results] == [
        ("unload", "C3"),
        ("load", "C3"),
    ]


def test_query_count_is_constant(
    client_as, auditor_user, log, django_assert_max_num_queries
):
    client = client_as(auditor_user)
    # Token lookup, count, page.
    with django_assert_max_num_queries(3):
        client.get(MOVEMENTS)
