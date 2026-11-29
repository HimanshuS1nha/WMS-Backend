"""Django admin. Only the shuttle is editable: the grid is fixed, and pallets and
movements change through the API so every change is validated and logged."""

from django.contrib import admin

from .models import Location, Movement, Pallet, Shuttle


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Location)
class LocationAdmin(ReadOnlyAdmin):
    list_display = ("code", "column", "row", "kind")
    list_filter = ("kind", "column", "row")


@admin.register(Pallet)
class PalletAdmin(ReadOnlyAdmin):
    list_display = (
        "pallet_number",
        "barcode",
        "product_name",
        "quantity",
        "status",
        "location",
        "loaded_at",
        "unloaded_at",
    )
    list_filter = ("status",)
    search_fields = ("pallet_number", "barcode", "product_name")
    list_select_related = ("location",)


@admin.register(Movement)
class MovementAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "kind", "pallet", "location", "performed_by")
    list_filter = ("kind",)
    list_select_related = ("pallet", "location", "performed_by")


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent", "last_operation_at")
    fields = (
        "identifier",
        "status",
        "battery_percent",
        "last_operation_at",
        "updated_at",
    )
    readonly_fields = ("identifier", "last_operation_at", "updated_at")

    def has_add_permission(self, request):
        return not Shuttle.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
