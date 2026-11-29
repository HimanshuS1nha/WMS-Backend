"""Demo data for `seed_demo` and `reset_demo`. See "Seeding and evaluation setup" in
plan.md. Everything here is safe to run repeatedly."""

import os
import random
from dataclasses import dataclass, field
from datetime import timedelta

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import Role, User

from .models import (
    Location,
    LocationKind,
    Movement,
    MovementKind,
    Pallet,
    PalletStatus,
    Shuttle,
)

SHUTTLE_ID = "SH-01"
SHUTTLE_BATTERY = 87
HISTORY_SEED = 20261201
HISTORY_DAYS = 7
FINAL_OCCUPIED = 14
PRODUCTS = (
    "Steel brackets",
    "Copper wire 2.5mm",
    "Hydraulic oil 20L",
    "Bearing kit 6204",
    "Packing tape",
    "Safety gloves",
    "LED panels",
    "Cable ties",
)


@dataclass
class SeedReport:
    users: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    shuttle_created: bool = False
    history: str = ""


# Shuttle


def ensure_shuttle():
    """Create SH-01 if there is no shuttle. Never changes an existing one."""
    if Shuttle.objects.exists():
        return False
    Shuttle.objects.create(
        identifier=SHUTTLE_ID, status="idle", battery_percent=SHUTTLE_BATTERY
    )
    return True


# Demo users


def _env_pair(role):
    prefix = f"EVAL_{role.upper()}"
    username = os.environ.get(f"{prefix}_USERNAME", "").strip()
    password = os.environ.get(f"{prefix}_PASSWORD", "")
    return prefix, username, password


def ensure_demo_users(report):
    """Create or update one user per role from EVAL_*. Touches no other user."""
    demo = {}
    for role in (Role.ADMIN, Role.AUDITOR, Role.TECHNICIAN):
        prefix, username, password = _env_pair(role)
        if not username or not password:
            report.warnings.append(
                f"{prefix}_USERNAME / {prefix}_PASSWORD not set: "
                f"skipping the {role} demo user."
            )
            continue

        user = User.objects.filter(username=username).first()
        created = user is None
        if created:
            user = User(username=username)

        try:
            validate_password(password, user)
        except ValidationError as exc:
            report.warnings.append(
                f"{prefix}_PASSWORD breaks the password rules ({' '.join(exc.messages)}) "
                "but is set anyway so the demo login works."
            )

        password_changed = created or not user.check_password(password)
        if password_changed:
            user.set_password(password)
        user.role = role
        user.is_active = True
        user.is_staff = user.is_superuser = role == Role.ADMIN
        user.save()
        if password_changed and not created:
            Token.objects.filter(user=user).delete()

        demo[role] = user
        action = "created" if created else "updated"
        report.users.append(f"{role} demo user {username!r} {action}")
    return demo


# Warehouse history


def _performers(demo):
    return [demo[role] for role in (Role.TECHNICIAN, Role.ADMIN) if role in demo]


def plan_history(now, rng=None):
    """Simulate 7 days of loads and unloads ending just before `now`.

    Returns pallet dicts in load order. Events are generated in time order against
    an in-memory map, so no location ever holds two pallets and every unload follows
    its load. The same seed gives the same pattern relative to `now`.
    """
    rng = rng or random.Random(HISTORY_SEED)
    codes = list(
        Location.objects.filter(kind=LocationKind.STORAGE).values_list(
            "code", flat=True
        )
    )
    start = now - timedelta(days=HISTORY_DAYS)
    settle = now - timedelta(hours=2)
    end = now - timedelta(minutes=5)

    pallets = []
    stored = {}  # code -> pallet dict

    def load(at):
        code = rng.choice(sorted(set(codes) - set(stored)))
        n = len(pallets) + 1
        pallet = {
            "pallet_number": f"PLT-{1000 + n}",
            "barcode": f"400{n:010d}",
            "product_name": rng.choice(PRODUCTS),
            "quantity": rng.randint(5, 400),
            "code": code,
            "loaded_at": at,
            "unloaded_at": None,
            "loader": rng.random(),
            "unloader": None,
        }
        pallets.append(pallet)
        stored[code] = pallet

    def unload(at):
        code = rng.choice(sorted(stored))
        pallet = stored.pop(code)
        pallet["unloaded_at"] = at
        pallet["unloader"] = rng.random()

    t = start
    while True:
        t += timedelta(minutes=rng.randint(40, 200))
        if t >= settle:
            break
        progress = (t - start) / (settle - start)
        target = 8 + (FINAL_OCCUPIED - 8) * progress
        load_chance = min(0.9, max(0.1, 0.5 + (target - len(stored)) * 0.15))
        if not stored or (len(stored) < len(codes) and rng.random() < load_chance):
            load(t)
        else:
            unload(t)

    # Land on exactly FINAL_OCCUPIED in the last two hours.
    gap = (end - settle) / (abs(len(stored) - FINAL_OCCUPIED) + 1)
    t = settle
    while len(stored) != FINAL_OCCUPIED:
        t += gap
        (load if len(stored) < FINAL_OCCUPIED else unload)(t)
    return pallets


def seed_history(performers, now=None):
    """Write the planned history. Caller checks the Pallet table is empty."""
    now = now or timezone.now()
    plan = plan_history(now)
    locations = {loc.code: loc for loc in Location.objects.all()}

    def who(roll):
        return performers[int(roll * len(performers))]

    pallets = Pallet.objects.bulk_create(
        [
            Pallet(
                pallet_number=p["pallet_number"],
                barcode=p["barcode"],
                product_name=p["product_name"],
                quantity=p["quantity"],
                location=None if p["unloaded_at"] else locations[p["code"]],
                status=PalletStatus.UNLOADED
                if p["unloaded_at"]
                else PalletStatus.STORED,
                loaded_at=p["loaded_at"],
                loaded_by=who(p["loader"]),
                unloaded_at=p["unloaded_at"],
                unloaded_by=who(p["unloader"]) if p["unloaded_at"] else None,
            )
            for p in plan
        ]
    )

    movements = []
    for p, pallet in zip(plan, pallets, strict=True):
        location = locations[p["code"]]
        movements.append(
            Movement(
                kind=MovementKind.LOAD,
                pallet=pallet,
                location=location,
                performed_by=pallet.loaded_by,
                created_at=p["loaded_at"],
            )
        )
        if p["unloaded_at"]:
            movements.append(
                Movement(
                    kind=MovementKind.UNLOAD,
                    pallet=pallet,
                    location=location,
                    performed_by=pallet.unloaded_by,
                    created_at=p["unloaded_at"],
                )
            )
    movements.sort(key=lambda m: m.created_at)
    Movement.objects.bulk_create(movements)

    last = movements[-1].created_at
    Shuttle.objects.filter(
        Q(last_operation_at__isnull=True) | Q(last_operation_at__lt=last)
    ).update(last_operation_at=last)
    stored = sum(1 for p in plan if not p["unloaded_at"])
    return f"{len(pallets)} pallets and {len(movements)} movements, {stored} in stock"


def seed_demo(now=None):
    report = SeedReport()
    with transaction.atomic():
        report.shuttle_created = ensure_shuttle()
        demo = ensure_demo_users(report)

        # Lock the shuttle so a concurrent load can't slip in between the check
        # and the inserts (Postgres; SQLite already holds the write lock).
        Shuttle.objects.select_for_update().order_by("id").first()
        if Pallet.objects.exists():
            report.history = "pallets already exist: history left alone"
        elif not (performers := _performers(demo)):
            report.history = "skipped"
            report.warnings.append(
                "No technician or admin demo user, so no history was created. "
                "Set their EVAL_* variables and run seed_demo again."
            )
        else:
            report.history = seed_history(performers, now)
    return report


def reset_demo(now=None):
    """Delete all pallets and movements, reset the shuttle, then seed again."""
    with transaction.atomic():
        Movement.objects.all().delete()
        Pallet.objects.all().delete()
        Shuttle.objects.update(
            status="idle", battery_percent=SHUTTLE_BATTERY, last_operation_at=None
        )
        return seed_demo(now)
