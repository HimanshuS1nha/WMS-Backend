import pytest
from rest_framework.test import APIClient

from accounts.models import Role
from warehouse.models import Movement, Pallet, Shuttle

from .factories import stored_pallet

pytestmark = pytest.mark.django_db


def unload_url(code):
    return f"/api/locations/{code}/unload/"


@pytest.fixture
def tech(client_as, tech_user):
    return client_as(tech_user)


@pytest.fixture
def pallet(tech_user):
    return stored_pallet(tech_user, "B2", pallet_number="PLT-0042")


def unload(client, code, pallet_id):
    return client.post(unload_url(code), {"pallet_id": pallet_id}, format="json")


def assert_conflict(response, code):
    assert response.status_code == 409, response.content
    assert response.json()["code"] == code


def assert_still_stored(pallet):
    pallet.refresh_from_db()
    assert pallet.status == "stored"
    assert pallet.location.code == "B2"
    assert not Movement.objects.filter(kind="unload").exists()


# Success


@pytest.mark.parametrize("role", [Role.TECHNICIAN, Role.ADMIN])
def test_unload_succeeds(client_as, role_users, pallet, role):
    user = role_users[role]

    response = unload(client_as(user), "B2", pallet.pk)

    assert response.status_code == 200, response.content
    body = response.json()
    assert body["id"] == pallet.pk
    assert body["status"] == "unloaded"
    assert body["location"] is None
    assert body["unloaded_by"] == user.username

    pallet.refresh_from_db()
    assert pallet.status == "unloaded"
    assert pallet.location is None
    assert pallet.unloaded_by == user
    movement = Movement.objects.get(kind="unload")
    assert (movement.pallet, movement.location.code) == (pallet, "B2")
    assert movement.performed_by == user
    assert movement.created_at == pallet.unloaded_at
    assert Shuttle.objects.get().last_operation_at == pallet.unloaded_at


def test_unload_frees_the_map_cell(tech, pallet):
    unload(tech, "b2", pallet.pk)
    cells = {loc["code"]: loc for loc in tech.get("/api/locations/").json()}
    assert cells["B2"]["state"] == "free"
    assert cells["B2"]["pallet"] is None


def test_same_pallet_number_can_be_loaded_again(tech, pallet):
    assert unload(tech, "B2", pallet.pk).status_code == 200
    response = tech.post(
        "/api/pallets/load/",
        {
            "pallet_number": "PLT-0042",
            "barcode": pallet.barcode,
            "product_name": "Back again",
            "quantity": 5,
            "destination": "B2",
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    assert Pallet.objects.filter(pallet_number="PLT-0042").count() == 2


# Access


def test_auditor_gets_403(client_as, auditor_user, pallet):
    assert unload(client_as(auditor_user), "B2", pallet.pk).status_code == 403
    assert_still_stored(pallet)


def test_anonymous_gets_401(pallet):
    assert unload(APIClient(), "B2", pallet.pk).status_code == 401
    assert_still_stored(pallet)


# Location state


def test_empty_location_is_409(tech, pallet):
    assert_conflict(unload(tech, "C3", pallet.pk), "location_empty")
    assert_still_stored(pallet)


def test_a1_is_rejected(tech, pallet):
    response = unload(tech, "A1", pallet.pk)
    assert response.status_code == 400
    assert response.json()["code"] == "not_storage"
    assert_still_stored(pallet)


def test_unknown_location_is_404(tech, pallet):
    assert unload(tech, "F1", pallet.pk).status_code == 404


def test_stale_pallet_id_is_409(tech, tech_user, pallet):
    """Another session unloaded the pallet the user saw and loaded a new one."""
    seen = pallet.pk
    tech.post(unload_url("B2"), {"pallet_id": seen}, format="json")
    replacement = stored_pallet(tech_user, "B2", pallet_number="PLT-0099")

    response = unload(tech, "B2", seen)

    assert_conflict(response, "stale_selection")
    assert "PLT-0099" in response.json()["detail"]
    replacement.refresh_from_db()
    assert replacement.status == "stored"


def test_second_unload_of_same_pallet_is_409(tech, pallet):
    assert unload(tech, "B2", pallet.pk).status_code == 200
    assert_conflict(unload(tech, "B2", pallet.pk), "location_empty")


@pytest.mark.parametrize("body", [{}, {"pallet_id": "abc"}, {"pallet_id": 0}])
def test_bad_pallet_id_is_400(tech, pallet, body):
    response = tech.post(unload_url("B2"), body, format="json")
    assert response.status_code == 400
    assert "pallet_id" in response.json()["fields"]
    assert_still_stored(pallet)


# Shuttle


@pytest.mark.parametrize("status", ["fault", "offline", "charging", "busy"])
def test_unavailable_shuttle_is_409(tech, pallet, status):
    Shuttle.objects.update(status=status)
    assert_conflict(unload(tech, "B2", pallet.pk), "shuttle_unavailable")
    assert_still_stored(pallet)
