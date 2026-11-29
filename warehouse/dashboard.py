"""Dashboard figures. See "Dashboard and history" in plan.md.

History is rebuilt from pallet lifecycles, with no snapshot table. For a past day,
`occupied` is the number of pallets in stock at the end of that day in
WAREHOUSE_TIME_ZONE: loaded before the next local midnight and not unloaded by then.
Today's point is the live count, so it always matches the map.
"""

from collections import Counter
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import COLUMNS, IN_STOCK, ROWS, Location, LocationKind, Movement, Pallet
from .serializers import MovementSerializer

HISTORY_DAYS = 7
OLDEST_LIMIT = 5
RECENT_MOVEMENTS_LIMIT = 10


def _end_of_day(day, tz):
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)


def _in_stock_at(moment):
    return Q(loaded_at__lt=moment) & (
        Q(unloaded_at__isnull=True) | Q(unloaded_at__gte=moment)
    )


def _history(today, tz, occupied_now, total):
    past_days = [today - timedelta(days=n) for n in range(HISTORY_DAYS - 1, 0, -1)]
    counts = Pallet.objects.aggregate(
        **{
            f"d{i}": Count("id", filter=_in_stock_at(_end_of_day(day, tz)))
            for i, day in enumerate(past_days)
        }
    )
    points = [(day, counts[f"d{i}"]) for i, day in enumerate(past_days)]
    points.append((today, occupied_now))
    return [
        {"date": day, "occupied": occupied, "free": total - occupied}
        for day, occupied in points
    ]


def _breakdown(locations, occupied_ids, key, values, label):
    totals = Counter(getattr(loc, key) for loc in locations)
    occupied = Counter(getattr(loc, key) for loc in locations if loc.pk in occupied_ids)
    return [
        {
            label: value,
            "occupied": occupied[value],
            "free": totals[value] - occupied[value],
            "total": totals[value],
        }
        for value in values
    ]


def build_dashboard(now=None):
    now = now or timezone.now()
    tz = ZoneInfo(settings.WAREHOUSE_TIME_ZONE)
    today = now.astimezone(tz).date()

    in_stock = Pallet.objects.filter(IN_STOCK)
    storage = list(Location.objects.filter(kind=LocationKind.STORAGE))
    occupied_ids = set(in_stock.values_list("location_id", flat=True))
    total = len(storage)
    occupied = len(occupied_ids)

    oldest = in_stock.select_related("location").order_by("loaded_at", "id")[
        :OLDEST_LIMIT
    ]
    products = (
        in_stock.values("product_name")
        .annotate(pallets=Count("id"), quantity=Sum("quantity"))
        .order_by("-quantity", "product_name")
    )
    recent = Movement.objects.select_related(
        "pallet", "location", "performed_by"
    ).order_by("-created_at", "-id")[:RECENT_MOVEMENTS_LIMIT]

    return {
        "generated_at": now,
        "time_zone": settings.WAREHOUSE_TIME_ZONE,
        "current": {
            "occupied": occupied,
            "free": total - occupied,
            "total": total,
            "utilisation_percent": round(occupied * 100 / total, 1) if total else 0.0,
        },
        "history": _history(today, tz, occupied, total),
        "by_column": _breakdown(storage, occupied_ids, "column", COLUMNS, "column"),
        "by_row": _breakdown(storage, occupied_ids, "row", ROWS, "row"),
        "oldest_pallets": [
            {
                "id": pallet.pk,
                "pallet_number": pallet.pallet_number,
                "product_name": pallet.product_name,
                "quantity": pallet.quantity,
                "location": pallet.location.code,
                "loaded_at": pallet.loaded_at,
                "dwell_seconds": int((now - pallet.loaded_at).total_seconds()),
            }
            for pallet in oldest
        ],
        "products": list(products),
        "recent_movements": MovementSerializer(recent, many=True).data,
    }
