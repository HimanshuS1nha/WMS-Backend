import pytest
from rest_framework.test import APIClient

from accounts.models import Role
from warehouse import services
from warehouse.models import Movement, Pallet, Shuttle

from .factories import stored_pallet

pytestmark = pytest.mark.django_db

LOAD = "/api/pallets/load/"


def payload(**overrides):
    data = {
        "pallet_number": "PLT-0042",
        "barcode": "4006381333931",
        "product_name": "Blue Widgets",
        "quantity": 24,
        "destination": "B2",
    }
    data.update(overrides)
    return data


@pytest.fixture
def tech(client_as, tech_user):
    return client_as(tech_user)


def set_shuttle(status):
    Shuttle.objects.update(status=status)


def assert_conflict(response, code):
    assert response.status_code == 409, response.content
    assert response.json()["code"] == code


def assert_field_error(response, field):
    assert response.status_code == 400, response.content
    assert field in response.json()["fields"], response.json()


# Success


@pytest.mark.parametrize("role", [Role.TECHNICIAN, Role.ADMIN])
def test_load_succeeds(client_as, role_users, role):
    user = role_users[role]
    response = client_as(user).post(LOAD, payload(), format="json")

    assert response.status_code == 201, response.content
    body = response.json()
    assert body["code"] == "B2"
    assert body["state"] == "occupied"
    assert body["pallet"]["pallet_number"] == "PLT-0042"
    assert body["pallet"]["loaded_by"] == user.username

    pallet = Pallet.objects.get()
    assert (pallet.status, pallet.location.code, pallet.quantity) == (
        "stored",
        "B2",
        24,
    )
    movement = Movement.objects.get()
    assert (movement.kind, movement.pallet, movement.location.code) == (
        "load",
        pallet,
        "B2",
    )
    assert movement.performed_by == user
    assert movement.created_at == pallet.loaded_at
    assert Shuttle.objects.get().last_operation_at == pallet.loaded_at


def test_load_normalises_input(tech):
    response = tech.post(
        LOAD,
        payload(pallet_number="  plt-7 ", product_name="  Bolts  ", destination="c3"),
        format="json",
    )
    assert response.status_code == 201, response.content
    pallet = Pallet.objects.get()
    assert (pallet.pallet_number, pallet.product_name, pallet.location.code) == (
        "PLT-7",
        "Bolts",
        "C3",
    )


def test_load_shows_on_the_map(tech):
    tech.post(LOAD, payload(), format="json")
    cells = {loc["code"]: loc for loc in tech.get("/api/locations/").json()}
    assert cells["B2"]["state"] == "occupied"


# Access


def test_auditor_gets_403(client_as, auditor_user):
    response = client_as(auditor_user).post(LOAD, payload(), format="json")
    assert response.status_code == 403
    assert not Pallet.objects.exists()


def test_anonymous_gets_401():
    assert APIClient().post(LOAD, payload(), format="json").status_code == 401


# Destination


def test_a1_is_rejected(tech):
    response = tech.post(LOAD, payload(destination="A1"), format="json")
    assert_field_error(response, "destination")
    assert "transfer point" in response.json()["fields"]["destination"][0]
    assert not Pallet.objects.exists()


@pytest.mark.parametrize("destination", ["F9", "Z1", "", "B22"])
def test_unknown_destination_is_rejected(tech, destination):
    response = tech.post(LOAD, payload(destination=destination), format="json")
    assert_field_error(response, "destination")
    assert not Pallet.objects.exists()


def test_occupied_destination_is_409(tech, tech_user):
    stored_pallet(tech_user, "B2")
    assert_conflict(tech.post(LOAD, payload(), format="json"), "location_occupied")
    assert Pallet.objects.count() == 1


# Duplicates


def test_duplicate_pallet_number_is_409(tech, tech_user):
    stored_pallet(tech_user, "C3", pallet_number="PLT-0042")
    response = tech.post(LOAD, payload(pallet_number="plt-0042"), format="json")
    assert_conflict(response, "duplicate_pallet")
    assert "C3" in response.json()["detail"]


def test_duplicate_barcode_is_409(tech, tech_user):
    stored_pallet(tech_user, "C3", barcode="4006381333931")
    assert_conflict(tech.post(LOAD, payload(), format="json"), "duplicate_barcode")


def test_constraint_race_maps_to_409(tech, tech_user, monkeypatch):
    """Two requests pass the check together; the constraint catches the second."""
    real = services.find_load_conflict
    calls = []

    def miss_first_time(*args):
        calls.append(args)
        return None if len(calls) == 1 else real(*args)

    monkeypatch.setattr(services, "find_load_conflict", miss_first_time)
    stored_pallet(tech_user, "B2")

    assert_conflict(tech.post(LOAD, payload(), format="json"), "location_occupied")
    assert len(calls) == 2
    assert Pallet.objects.count() == 1
    assert not Movement.objects.exists()


# Field validation


@pytest.mark.parametrize("quantity", [0, -1, 100001, 2.5, "abc", "", None, True])
def test_bad_quantity_is_rejected(tech, quantity):
    assert_field_error(
        tech.post(LOAD, payload(quantity=quantity), format="json"), "quantity"
    )
    assert not Pallet.objects.exists()


@pytest.mark.parametrize("quantity", [1, 100000])
def test_quantity_limits_are_accepted(tech, quantity):
    assert tech.post(LOAD, payload(quantity=quantity), format="json").status_code == 201


@pytest.mark.parametrize(
    "pallet_number", ["PL", "P" * 33, "PLT_01", "PLT 01", "PLT/01", ""]
)
def test_bad_pallet_number_is_rejected(tech, pallet_number):
    response = tech.post(LOAD, payload(pallet_number=pallet_number), format="json")
    assert_field_error(response, "pallet_number")


@pytest.mark.parametrize("barcode", ["123", "B" * 65, "12 34 56", "1234_5678", ""])
def test_bad_barcode_is_rejected(tech, barcode):
    assert_field_error(
        tech.post(LOAD, payload(barcode=barcode), format="json"), "barcode"
    )


@pytest.mark.parametrize("product_name", ["", "   ", "x" * 121])
def test_bad_product_name_is_rejected(tech, product_name):
    response = tech.post(LOAD, payload(product_name=product_name), format="json")
    assert_field_error(response, "product_name")


def test_missing_fields_are_reported_together(tech):
    response = tech.post(LOAD, {}, format="json")
    assert_field_error(response, "pallet_number")
    assert set(response.json()["fields"]) == {
        "pallet_number",
        "barcode",
        "product_name",
        "quantity",
        "destination",
    }


# Shuttle


@pytest.mark.parametrize("status", ["fault", "offline", "charging", "busy"])
def test_unavailable_shuttle_is_409(tech, status):
    set_shuttle(status)
    response = tech.post(LOAD, payload(), format="json")
    assert_conflict(response, "shuttle_unavailable")
    assert response.json()["detail"] == f"Shuttle is unavailable ({status})."
    assert not Pallet.objects.exists()


def test_missing_shuttle_is_409(tech):
    Shuttle.objects.all().delete()
    assert_conflict(tech.post(LOAD, payload(), format="json"), "shuttle_unavailable")


def test_field_errors_come_before_shuttle_state(tech):
    set_shuttle("fault")
    assert_field_error(tech.post(LOAD, payload(quantity=0), format="json"), "quantity")
