"""Mobile lifecycle admin configuration."""
from django.contrib import admin

from apps.mobile.models import MobileAppConfig


@admin.register(MobileAppConfig)
class MobileAppConfigAdmin(admin.ModelAdmin):
    """Admin interface for MobileAppConfig model."""

    list_display = [
        "platform",
        "min_supported_version",
        "latest_version",
        "maintenance_mode",
        "store_url",
    ]
    list_filter = ["platform", "maintenance_mode"]
