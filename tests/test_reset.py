import os
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from accounts.models import Role, User
from warehouse.models import Location, Movement, Pallet, Shuttle
from warehouse.seed import FINAL_OCCUPIED

from .factories import stored_pallet

pytestmark = pytest.mark.django_db


@pytest.fixture
def warehouse(eval_env, make_user):
    """Seeded history plus one pallet loaded by a non-demo user."""
    call_command("seed_demo", stdout=StringIO(), stderr=StringIO())
    free = (
        Location.objects.filter(kind="storage")
        .exclude(pallets__status="stored")
        .first()
    )
    stored_pallet(make_user("extra"), free.code, pallet_number="PLT-EXTRA")
    return {"pallets": Pallet.objects.count(), "users": User.objects.count()}


def reset(*args):
    out = StringIO()
    call_command("reset_demo", *args, stdout=out, stderr=StringIO())
    return out.getvalue()


def assert_untouched(before):
    assert Pallet.objects.count() == before["pallets"]
    assert User.objects.count() == before["users"]


def test_refuses_without_flags(warehouse):
    with pytest.raises(CommandError, match="without --yes"):
        reset()
    assert_untouched(warehouse)


def test_refuses_without_path(warehouse):
    with pytest.raises(CommandError, match="--sqlite-path"):
        reset("--yes")
    assert_untouched(warehouse)


def test_refuses_path_without_yes(warehouse, settings):
    with pytest.raises(CommandError, match="without --yes"):
        reset("--sqlite-path", str(settings.SQLITE_PATH))
    assert_untouched(warehouse)


def test_refuses_mismatched_path(warehouse, tmp_path):
    with pytest.raises(CommandError, match="does not match SQLITE_PATH"):
        reset("--yes", "--sqlite-path", str(tmp_path / "other.sqlite3"))
    assert_untouched(warehouse)


def test_refuses_on_postgres(warehouse, settings, monkeypatch):
    monkeypatch.setattr(connection, "vendor", "postgresql")
    with pytest.raises(CommandError, match="Refusing to reset a postgresql database"):
        reset("--yes", "--sqlite-path", str(settings.SQLITE_PATH))
    monkeypatch.undo()
    assert_untouched(warehouse)


def test_resets_and_reseeds(warehouse, settings, make_user):
    outsider = make_user("outsider", role=Role.AUDITOR)
    Shuttle.objects.update(status="fault", battery_percent=3)

    out = reset("--yes", "--sqlite-path", str(settings.SQLITE_PATH))

    assert "reset_demo done" in out
    assert Pallet.objects.filter(status="stored").count() == FINAL_OCCUPIED
    assert not Pallet.objects.filter(pallet_number="PLT-EXTRA").exists()
    assert User.objects.filter(username="extra").exists()
    assert Movement.objects.exists()
    shuttle = Shuttle.objects.get()
    assert (shuttle.status, shuttle.battery_percent) == ("idle", 87)
    assert User.objects.filter(pk=outsider.pk).exists()


def test_relative_path_resolves_from_current_directory(
    warehouse, settings, monkeypatch
):
    monkeypatch.chdir(settings.SQLITE_PATH.parent)
    out = reset("--yes", "--sqlite-path", os.path.basename(settings.SQLITE_PATH))
    assert "reset_demo done" in out
