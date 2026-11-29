from rest_framework import serializers

from .models import LocationKind, Movement, Pallet, Shuttle


class PalletSummarySerializer(serializers.ModelSerializer):
    """The pallet as shown on a map cell and in the details panel."""

    loaded_by = serializers.CharField(source="loaded_by.username", read_only=True)

    class Meta:
        model = Pallet
        fields = (
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "loaded_at",
            "loaded_by",
        )


class LocationSerializer(serializers.Serializer):
    """Needs a queryset built with `Location.objects.with_current_pallet()`."""

    code = serializers.CharField()
    column = serializers.CharField()
    row = serializers.IntegerField()
    kind = serializers.CharField()
    state = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    def get_state(self, location):
        if location.kind == LocationKind.TRANSFER:
            return "transfer"
        return "occupied" if location.current_pallet else "free"

    def get_pallet(self, location):
        pallet = location.current_pallet
        return PalletSummarySerializer(pallet).data if pallet else None


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.SlugRelatedField(slug_field="code", read_only=True)
    loaded_by = serializers.CharField(source="loaded_by.username", read_only=True)
    unloaded_by = serializers.CharField(
        source="unloaded_by.username", read_only=True, default=None
    )

    class Meta:
        model = Pallet
        fields = (
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "status",
            "location",
            "loaded_at",
            "loaded_by",
            "unloaded_at",
            "unloaded_by",
        )


class PalletMovementSerializer(serializers.ModelSerializer):
    location = serializers.SlugRelatedField(slug_field="code", read_only=True)
    performed_by = serializers.CharField(source="performed_by.username", read_only=True)

    class Meta:
        model = Movement
        fields = ("id", "kind", "location", "performed_by", "created_at")


class PalletDetailSerializer(PalletSerializer):
    movements = PalletMovementSerializer(many=True, read_only=True)

    class Meta(PalletSerializer.Meta):
        fields = PalletSerializer.Meta.fields + ("movements",)


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = (
            "identifier",
            "status",
            "battery_percent",
            "last_operation_at",
            "updated_at",
        )
