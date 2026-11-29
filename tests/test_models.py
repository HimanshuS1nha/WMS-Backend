from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import Role
from warehouse.models import Location, Pallet, PalletStatus, Shuttle

from .factories import stored_pallet, unloaded_pallet

pytestmark = pytest.mark.django_db


def violates(fn):
    with pytest.raises(IntegrityError), transaction.atomic():
        fn()


def test_migration_creates_the_grid_and_shuttle():
    assert Location.objects.count() == 25
    assert list(
        Location.objects.filter(kind="transfer").values_list("code", flat=True)
    ) == ["A1"]
    assert Location.objects.filter(kind="storage").count() == 24
    assert Location.objects.first().code == "A1"
    assert Shuttle.objects.get().identifier == "SH-01"


def test_one_stored_pallet_per_location(tech_user):
    stored_pallet(tech_user, "B2")
    violates(lambda: stored_pallet(tech_user, "B2"))


def test_pallet_number_and_barcode_unique_in_stock(tech_user):
    stored_pallet(tech_user, "B2", pallet_number="PLT-1", barcode="BC-1")
    violates(lambda: stored_pallet(tech_user, "B3", pallet_number="PLT-1"))
    violates(lambda: stored_pallet(tech_user, "B3", barcode="BC-1"))


def test_unloaded_pallets_do_not_block_reuse(tech_user):
    now = timezone.now()
    unloaded_pallet(
        tech_user, now - timedelta(hours=2), now, pallet_number="PLT-1", barcode="BC-1"
    )
    stored_pallet(tech_user, "B2", pallet_number="PLT-1", barcode="BC-1")
    assert Pallet.objects.filter(pallet_number="PLT-1").count() == 2


@pytest.mark.parametrize("quantity", [0, 100001])
def test_quantity_range(tech_user, quantity):
    violates(lambda: stored_pallet(tech_user, "B2", quantity=quantity))


def test_stored_pallet_needs_a_location(tech_user):
    violates(lambda: stored_pallet(tech_user, "B2", location=None))


def test_unloaded_pallet_needs_unload_fields(tech_user):
    now = timezone.now()
    violates(lambda: unloaded_pallet(tech_user, now, None))
    violates(lambda: unloaded_pallet(tech_user, now, now, unloaded_by=None))
    violates(
        lambda: unloaded_pallet(
            tech_user, now, now, location=Location.objects.get(code="B2")
        )
    )


def test_unload_cannot_precede_load(tech_user):
    now = timezone.now()
    violates(lambda: unloaded_pallet(tech_user, now, now - timedelta(seconds=1)))


def test_status_must_be_known(tech_user):
    violates(lambda: stored_pallet(tech_user, "B2", status="lost"))
    assert PalletStatus.values == ["stored", "unloaded"]


@pytest.mark.parametrize("battery", [-1, 101])
def test_shuttle_battery_range(battery):
    shuttle = Shuttle.objects.get()
    shuttle.battery_percent = battery
    with pytest.raises(IntegrityError), transaction.atomic():
        shuttle.save()


def test_admin_pages_load(make_user, tech_user):
    stored_pallet(tech_user, "B2")
    admin = make_user("root", role=Role.ADMIN, is_staff=True, is_superuser=True)
    client = Client()
    client.force_login(admin)
    for model in ("location", "pallet", "movement", "shuttle"):
        assert client.get(f"/admin/warehouse/{model}/").status_code == 200, model
    shuttle = Shuttle.objects.get()
    assert (
        client.get(f"/admin/warehouse/shuttle/{shuttle.pk}/change/").status_code == 200
    )
    response = client.post(
        f"/admin/warehouse/shuttle/{shuttle.pk}/change/",
        {"status": "fault", "battery_percent": 40},
    )
    assert response.status_code == 302
    shuttle.refresh_from_db()
    assert (shuttle.status, shuttle.battery_percent) == ("fault", 40)
