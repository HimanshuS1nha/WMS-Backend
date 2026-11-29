"""Load and unload. Views stay thin and tests call these directly.

Every operation locks the shuttle row first. On Postgres that serialises all loads and
unloads, so the checks below can't race each other. SQLite serialises writes anyway
(atomic blocks start with BEGIN IMMEDIATE, see settings). The partial unique
constraints on Pallet are the last line: an IntegrityError is mapped to the same 409.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail, NotFound, ValidationError

from .exceptions import Conflict
from .models import (
    IN_STOCK,
    Location,
    Movement,
    MovementKind,
    Pallet,
    PalletStatus,
    Shuttle,
)


def _field_error(field, message, code):
    return ValidationError({field: [ErrorDetail(message, code=code)]})


def _storage_location(code, field=None):
    """Resolve a storage location code.

    `field` names the request body field the code came from, so errors land on it.
    Without one the code came from the URL: unknown is a 404, A1 a non-field 400.
    """
    code = code.strip().upper()
    location = Location.objects.filter(code=code).first()
    if location is None:
        if field is None:
            raise NotFound(f"Unknown location {code}.")
        raise _field_error(field, f"Unknown location {code}.", "unknown_location")
    if not location.is_storage:
        message = f"{code} is the transfer point and never holds stock."
        if field is None:
            raise ValidationError(ErrorDetail(message, code="not_storage"))
        raise _field_error(field, message, "not_storage")
    return location


def _lock_idle_shuttle():
    shuttle = Shuttle.objects.select_for_update().order_by("id").first()
    if shuttle is None:
        raise Conflict("No shuttle is configured.", code="shuttle_unavailable")
    if shuttle.status != "idle":
        raise Conflict(
            f"Shuttle is unavailable ({shuttle.status}).", code="shuttle_unavailable"
        )
    return shuttle


def _record_operation(shuttle, now):
    shuttle.last_operation_at = now
    shuttle.save(update_fields=["last_operation_at", "updated_at"])


def find_load_conflict(location, pallet_number, barcode):
    in_stock = Pallet.objects.filter(IN_STOCK)
    if in_stock.filter(location=location).exists():
        return Conflict(
            f"{location.code} is already occupied.", code="location_occupied"
        )
    same_number = (
        in_stock.filter(pallet_number=pallet_number).select_related("location").first()
    )
    if same_number:
        return Conflict(
            f"Pallet {pallet_number} is already in stock at {same_number.location.code}.",
            code="duplicate_pallet",
        )
    same_barcode = in_stock.filter(barcode=barcode).select_related("location").first()
    if same_barcode:
        return Conflict(
            f"Barcode {barcode} is already in stock at {same_barcode.location.code}.",
            code="duplicate_barcode",
        )
    return None


def load_pallet(*, user, pallet_number, barcode, product_name, quantity, destination):
    """Palletise at A1 and move straight to `destination`. Returns the new Pallet.

    Field formats are checked by LoadSerializer; this checks the warehouse state.
    """
    with transaction.atomic():
        location = _storage_location(destination, "destination")
        shuttle = _lock_idle_shuttle()

        conflict = find_load_conflict(location, pallet_number, barcode)
        if conflict:
            raise conflict

        now = timezone.now()
        try:
            with transaction.atomic():
                pallet = Pallet.objects.create(
                    pallet_number=pallet_number,
                    barcode=barcode,
                    product_name=product_name,
                    quantity=quantity,
                    location=location,
                    status=PalletStatus.STORED,
                    loaded_at=now,
                    loaded_by=user,
                )
        except IntegrityError:
            # Another request got in between the check and the insert.
            raise (
                find_load_conflict(location, pallet_number, barcode) or Conflict()
            ) from None

        Movement.objects.create(
            kind=MovementKind.LOAD,
            pallet=pallet,
            location=location,
            performed_by=user,
            created_at=now,
        )
        _record_operation(shuttle, now)
    return pallet


def unload_pallet(*, user, code, pallet_id):
    """Move the pallet at `code` back to A1, where it leaves stock. Returns it.

    `pallet_id` is the pallet the user saw. If another session has swapped it, this
    refuses rather than removing a pallet the user never looked at.
    """
    with transaction.atomic():
        location = _storage_location(code)
        shuttle = _lock_idle_shuttle()

        pallet = (
            Pallet.objects.select_for_update()
            .filter(IN_STOCK, location=location)
            .first()
        )
        if pallet is None:
            raise Conflict(f"{location.code} is empty.", code="location_empty")
        if pallet.pk != pallet_id:
            raise Conflict(
                f"{location.code} now holds pallet {pallet.pallet_number}. "
                "Review it and try again.",
                code="stale_selection",
            )

        now = timezone.now()
        pallet.status = PalletStatus.UNLOADED
        pallet.location = None
        pallet.unloaded_at = now
        pallet.unloaded_by = user
        pallet.save(update_fields=["status", "location", "unloaded_at", "unloaded_by"])
        Movement.objects.create(
            kind=MovementKind.UNLOAD,
            pallet=pallet,
            location=location,
            performed_by=user,
            created_at=now,
        )
        _record_operation(shuttle, now)
    return pallet
