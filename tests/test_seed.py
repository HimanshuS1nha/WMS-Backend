from datetime import datetime, timedelta
from io import StringIO
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import Role, User
from warehouse.dashboard import build_dashboard
from warehouse.models import Movement, Pallet, Shuttle
from warehouse.seed import FINAL_OCCUPIED, plan_history

pytestmark = pytest.mark.django_db

DEMO = {
    "ADMIN": ("demo_admin", "Admin-Demo-Pass-01"),
    "AUDITOR": ("demo_auditor", "Auditor-Demo-Pass-01"),
    "TECHNICIAN": ("demo_tech", "Tech-Demo-Pass-01"),
}


@pytest.fixture
def eval_env(monkeypatch):
    for role, (username, password) in DEMO.items():
        monkeypatch.setenv(f"EVAL_{role}_USERNAME", username)
        monkeypatch.setenv(f"EVAL_{role}_PASSWORD", password)


def seed():
    out, err = StringIO(), StringIO()
    call_command("seed_demo", stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def counts():
    return (User.objects.count(), Pallet.objects.count(), Movement.objects.count())


# Idempotency


def test_second_run_changes_nothing(eval_env, make_user):
    seed()
    first = counts()
    assert first[1] > 0

    outsider = make_user("outsider", role=Role.AUDITOR, first_name="Keep")
    seed()

    assert counts() == (first[0] + 1, first[1], first[2])
    outsider.refresh_from_db()
    assert (outsider.role, outsider.first_name, outsider.is_active) == (
        "auditor",
        "Keep",
        True,
    )


def test_existing_pallets_block_history(eval_env, make_user):
    from .factories import stored_pallet

    stored_pallet(make_user("someone"), "B2")
    out, _ = seed()
    assert Pallet.objects.count() == 1
    assert "history left alone" in out


# Demo users


def test_creates_one_user_per_role(eval_env):
    seed()
    for role, (username, password) in DEMO.items():
        user = User.objects.get(username=username)
        assert user.role == role.lower()
        assert user.check_password(password)
        assert user.is_active
    admin = User.objects.get(username="demo_admin")
    assert admin.is_staff and admin.is_superuser
    tech = User.objects.get(username="demo_tech")
    assert not tech.is_staff and not tech.is_superuser


def test_rerun_restores_demo_users(eval_env):
    seed()
    tech = User.objects.get(username="demo_tech")
    tech.role, tech.is_active = Role.AUDITOR, False
    tech.set_password("Something-Else-99")
    tech.save()

    seed()

    tech.refresh_from_db()
    assert tech.role == "technician"
    assert tech.is_active
    assert tech.check_password(DEMO["TECHNICIAN"][1])


def test_password_change_ends_sessions_but_same_password_does_not(
    eval_env, monkeypatch
):
    seed()
    tech = User.objects.get(username="demo_tech")
    token = Token.objects.create(user=tech)

    seed()
    assert Token.objects.filter(pk=token.pk).exists()

    monkeypatch.setenv("EVAL_TECHNICIAN_PASSWORD", "Brand-New-Pass-77")
    seed()
    assert not Token.objects.filter(user=tech).exists()
    tech.refresh_from_db()
    assert tech.check_password("Brand-New-Pass-77")


def test_missing_pair_warns_and_skips(eval_env, monkeypatch):
    monkeypatch.delenv("EVAL_AUDITOR_PASSWORD")
    _, err = seed()
    assert "EVAL_AUDITOR_USERNAME / EVAL_AUDITOR_PASSWORD not set" in err
    assert not User.objects.filter(username="demo_auditor").exists()
    assert User.objects.filter(username="demo_tech").exists()
    assert Pallet.objects.exists()


def test_weak_password_warns_but_is_set(eval_env, monkeypatch):
    monkeypatch.setenv("EVAL_AUDITOR_PASSWORD", "short")
    _, err = seed()
    assert "EVAL_AUDITOR_PASSWORD breaks the password rules" in err
    assert User.objects.get(username="demo_auditor").check_password("short")


def test_no_performer_skips_history_until_next_run(monkeypatch):
    for role in DEMO:
        monkeypatch.delenv(f"EVAL_{role}_USERNAME", raising=False)
        monkeypatch.delenv(f"EVAL_{role}_PASSWORD", raising=False)
    monkeypatch.setenv("EVAL_AUDITOR_USERNAME", "demo_auditor")
    monkeypatch.setenv("EVAL_AUDITOR_PASSWORD", DEMO["AUDITOR"][1])

    _, err = seed()
    assert "no history was created" in err
    assert not Pallet.objects.exists()

    monkeypatch.setenv("EVAL_TECHNICIAN_USERNAME", "demo_tech")
    monkeypatch.setenv("EVAL_TECHNICIAN_PASSWORD", DEMO["TECHNICIAN"][1])
    seed()
    assert Pallet.objects.exists()


# Shuttle


def test_shuttle_is_created_if_missing(eval_env):
    Shuttle.objects.all().delete()
    out, _ = seed()
    shuttle = Shuttle.objects.get()
    assert (shuttle.identifier, shuttle.status, shuttle.battery_percent) == (
        "SH-01",
        "idle",
        87,
    )
    assert "Created shuttle SH-01" in out


def test_existing_shuttle_is_left_alone(eval_env):
    Shuttle.objects.update(status="fault", battery_percent=12)
    seed()
    shuttle = Shuttle.objects.get()
    assert (shuttle.status, shuttle.battery_percent) == ("fault", 12)


# History


def relative(plan, now):
    return [
        (
            p["pallet_number"],
            p["code"],
            p["loaded_at"] - now,
            p["unloaded_at"] and p["unloaded_at"] - now,
        )
        for p in plan
    ]


def test_history_is_deterministic_relative_to_now():
    a = datetime(2026, 12, 1, 9, 0, tzinfo=ZoneInfo("UTC"))
    b = a + timedelta(days=40, hours=5)
    assert relative(plan_history(a), a) == relative(plan_history(b), b)


def test_history_replays_without_conflicts(eval_env):
    now = timezone.now()
    seed()

    occupied = {}
    in_stock = set()
    for movement in Movement.objects.select_related("pallet", "location").order_by(
        "created_at", "id"
    ):
        code, pallet = movement.location.code, movement.pallet
        if movement.kind == "load":
            assert code not in occupied, f"{code} double-booked"
            assert pallet.pallet_number not in in_stock
            occupied[code] = pallet.pk
            in_stock.add(pallet.pallet_number)
            assert movement.created_at == pallet.loaded_at
        else:
            assert occupied.pop(code) == pallet.pk
            in_stock.discard(pallet.pallet_number)
            assert movement.created_at == pallet.unloaded_at
        assert movement.created_at < now

    stored = Pallet.objects.filter(status="stored")
    assert len(occupied) == stored.count() == FINAL_OCCUPIED
    assert {p.location.code for p in stored.select_related("location")} == set(occupied)
    assert not stored.filter(location__code="A1").exists()

    first = Movement.objects.order_by("created_at").first().created_at
    assert now - first > timedelta(days=6)
    assert (
        Shuttle.objects.get().last_operation_at
        == Movement.objects.order_by("-created_at").first().created_at
    )


def test_history_feeds_the_dashboard(eval_env):
    seed()
    dashboard = build_dashboard()
    assert dashboard["current"]["occupied"] == FINAL_OCCUPIED
    assert dashboard["history"][-1]["occupied"] == FINAL_OCCUPIED
    past = [p["occupied"] for p in dashboard["history"][:-1]]
    assert all(0 < n < 24 for n in past)
    assert len(set(past)) > 1
    assert len(dashboard["recent_movements"]) == 10
    performers = set(Movement.objects.values_list("performed_by__username", flat=True))
    assert performers <= {"demo_tech", "demo_admin"}
