"""Build warehouse rows directly, bypassing the services, for read and history tests."""

from django.utils import timezone

from warehouse.models import Location, Pallet, PalletStatus

_counter = {"n": 0}


def _next():
    _counter["n"] += 1
    return _counter["n"]


def stored_pallet(user, code, loaded_at=None, **extra):
    n = _next()
    values = {
        "pallet_number": f"PLT-{n:04d}",
        "barcode": f"BC{n:06d}",
        "product_name": "Widgets",
        "quantity": 10,
        "location": Location.objects.get(code=code),
        "loaded_at": loaded_at or timezone.now(),
        "loaded_by": user,
    }
    values.update(extra)
    return Pallet.objects.create(**values)


def unloaded_pallet(user, loaded_at, unloaded_at, **extra):
    n = _next()
    values = {
        "pallet_number": f"PLT-{n:04d}",
        "barcode": f"BC{n:06d}",
        "product_name": "Widgets",
        "quantity": 10,
        "location": None,
        "status": PalletStatus.UNLOADED,
        "loaded_at": loaded_at,
        "loaded_by": user,
        "unloaded_at": unloaded_at,
        "unloaded_by": user,
    }
    values.update(extra)
    return Pallet.objects.create(**values)
