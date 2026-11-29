"""Warehouse data. See the data model section of plan.md.

Invariants that matter for correctness (one pallet per location, a pallet number or
barcode in stock at most once) are database constraints, so they hold even when two
requests race past the service-level checks.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_CODE = "A1"


class LocationKind(models.TextChoices):
    TRANSFER = "transfer", "Transfer"
    STORAGE = "storage", "Storage"


class PalletStatus(models.TextChoices):
    STORED = "stored", "Stored"
    UNLOADED = "unloaded", "Unloaded"


class MovementKind(models.TextChoices):
    LOAD = "load", "Load"
    UNLOAD = "unload", "Unload"


class ShuttleStatus(models.TextChoices):
    IDLE = "idle", "Idle"
    BUSY = "busy", "Busy"
    CHARGING = "charging", "Charging"
    FAULT = "fault", "Fault"
    OFFLINE = "offline", "Offline"


IN_STOCK = Q(status=PalletStatus.STORED)


class LocationQuerySet(models.QuerySet):
    def with_current_pallet(self):
        """Attach the stored pallet (if any) as `stored_pallets`, in one extra query."""
        return self.prefetch_related(
            models.Prefetch(
                "pallets",
                queryset=Pallet.objects.filter(IN_STOCK).select_related("loaded_by"),
                to_attr="stored_pallets",
            )
        )


class Location(models.Model):
    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=16, choices=LocationKind.choices)

    objects = LocationQuerySet.as_manager()

    class Meta:
        # Row-major, so A1 comes first and the list reads like the grid.
        ordering = ("row", "column")
        constraints = [
            models.UniqueConstraint(
                fields=("column", "row"), name="location_unique_cell"
            ),
            models.CheckConstraint(
                condition=Q(column__in=list(COLUMNS)), name="location_column_valid"
            ),
            models.CheckConstraint(
                condition=Q(row__gte=1, row__lte=5), name="location_row_valid"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=LocationKind.values), name="location_kind_valid"
            ),
        ]

    def __str__(self):
        return self.code

    @property
    def is_storage(self):
        return self.kind == LocationKind.STORAGE

    @property
    def current_pallet(self):
        """Needs `with_current_pallet()` on the queryset."""
        pallets = self.stored_pallets
        return pallets[0] if pallets else None


class Pallet(models.Model):
    """One row per load. Kept after unload, so history can be rebuilt from it."""

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pallets",
    )
    status = models.CharField(
        max_length=16, choices=PalletStatus.choices, default=PalletStatus.STORED
    )
    loaded_at = models.DateTimeField(default=timezone.now, db_index=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    unloaded_at = models.DateTimeField(null=True, blank=True, db_index=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ("-loaded_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("location",),
                condition=IN_STOCK,
                name="pallet_one_per_location",
            ),
            models.UniqueConstraint(
                fields=("pallet_number",),
                condition=IN_STOCK,
                name="pallet_number_once_in_stock",
            ),
            models.UniqueConstraint(
                fields=("barcode",),
                condition=IN_STOCK,
                name="pallet_barcode_once_in_stock",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=100000),
                name="pallet_quantity_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status=PalletStatus.STORED,
                        location__isnull=False,
                        unloaded_at__isnull=True,
                        unloaded_by__isnull=True,
                    )
                    | Q(
                        status=PalletStatus.UNLOADED,
                        location__isnull=True,
                        unloaded_at__isnull=False,
                        unloaded_by__isnull=False,
                    )
                ),
                name="pallet_status_fields_consistent",
            ),
            models.CheckConstraint(
                condition=Q(unloaded_at__isnull=True)
                | Q(unloaded_at__gte=F("loaded_at")),
                name="pallet_unloaded_after_loaded",
            ),
        ]

    def __str__(self):
        return self.pallet_number


class Movement(models.Model):
    """Append-only operation log."""

    kind = models.CharField(max_length=16, choices=MovementKind.choices)
    pallet = models.ForeignKey(
        Pallet, on_delete=models.PROTECT, related_name="movements"
    )
    location = models.ForeignKey(
        Location, on_delete=models.PROTECT, related_name="movements"
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=MovementKind.values), name="movement_kind_valid"
            ),
        ]

    def __str__(self):
        return f"{self.kind} {self.pallet} @ {self.location}"


class Shuttle(models.Model):
    identifier = models.CharField(max_length=16, unique=True)
    status = models.CharField(
        max_length=16, choices=ShuttleStatus.choices, default=ShuttleStatus.IDLE
    )
    battery_percent = models.PositiveSmallIntegerField(default=100)
    last_operation_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(battery_percent__gte=0, battery_percent__lte=100),
                name="shuttle_battery_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=ShuttleStatus.values),
                name="shuttle_status_valid",
            ),
        ]

    def __str__(self):
        return self.identifier
