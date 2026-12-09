"""Mobile lifecycle serializers for Pulse platform."""
from rest_framework import serializers

from apps.mobile.models import MobileAppConfig


class MobileAppConfigSerializer(serializers.ModelSerializer):
    """Serializer for MobileAppConfig model — all fields."""

    class Meta:
        model = MobileAppConfig
        fields = [
            "id",
            "platform",
            "min_supported_version",
            "latest_version",
            "maintenance_mode",
            "store_url",
            "force_update_message",
            "created_at",
            "updated_at",
        ]
