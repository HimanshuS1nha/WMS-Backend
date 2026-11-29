import re

from rest_framework import serializers

from .models import LocationKind, Movement, Pallet, Shuttle

PALLET_NUMBER_RE = re.compile(r"[A-Z0-9-]{3,32}")
BARCODE_RE = re.compile(r"[0-9A-Za-z-]{4,64}")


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


class MovementSerializer(PalletMovementSerializer):
    """A log entry with enough of the pallet to read on its own."""

    pallet = serializers.SerializerMethodField()

    class Meta(PalletMovementSerializer.Meta):
        fields = PalletMovementSerializer.Meta.fields + ("pallet",)

    def get_pallet(self, movement):
        pallet = movement.pallet
        return {
            "id": pallet.pk,
            "pallet_number": pallet.pallet_number,
            "product_name": pallet.product_name,
            "quantity": pallet.quantity,
        }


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


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=64)
    barcode = serializers.CharField(max_length=128)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    destination = serializers.CharField(max_length=8)

    def validate_pallet_number(self, value):
        value = value.upper()
        if not PALLET_NUMBER_RE.fullmatch(value):
            raise serializers.ValidationError(
                "Use 3 to 32 capital letters, digits or hyphens.",
                code="invalid_format",
            )
        return value

    def validate_barcode(self, value):
        if not BARCODE_RE.fullmatch(value):
            raise serializers.ValidationError(
                "Use 4 to 64 letters, digits or hyphens.", code="invalid_format"
            )
        return value


class UnloadSerializer(serializers.Serializer):
    pallet_id = serializers.IntegerField(min_value=1)
