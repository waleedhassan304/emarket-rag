"""Mobile lifecycle models for Pulse platform (WBS-08).

MobileAppConfig controls app version enforcement and maintenance mode.
"""
import re

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel

# Semver regex: MAJOR.MINOR.PATCH (non-negative integers)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_semver(version_str):
    """Parse semver string into tuple of ints. Returns None if invalid."""
    match = SEMVER_RE.match(version_str)
    if not match:
        return None
    return tuple(int(x) for x in match.groups())


class MobileAppConfig(UUIDModel, TimeStampedModel):
    """Mobile app configuration for version enforcement and maintenance mode.

    One record per platform (ios/android). Controls force-update thresholds
    and global maintenance mode. Queried by /api/v1/config/ endpoint.
    """

    PLATFORM_IOS = "ios"
    PLATFORM_ANDROID = "android"
    PLATFORM_CHOICES = [
        (PLATFORM_IOS, "iOS"),
        (PLATFORM_ANDROID, "Android"),
    ]

    platform = models.CharField(
        max_length=10,
        choices=PLATFORM_CHOICES,
        unique=True,
        help_text="Mobile platform (one config per platform).",
    )
    min_supported_version = models.CharField(
        max_length=20,
        help_text="Minimum version required (semver). Older versions see force-update.",
    )
    latest_version = models.CharField(
        max_length=20,
        help_text="Latest available version (semver).",
    )
    maintenance_mode = models.BooleanField(
        default=False,
        help_text="When True, all API requests return 503 (except /config/ and /health/).",
    )
    store_url = models.URLField(
        max_length=2048,
        blank=True,
        help_text="App Store or Play Store URL for update redirection.",
    )
    force_update_message = models.TextField(
        max_length=500,
        blank=True,
        help_text="Message shown to users when force-update is required.",
    )

    class Meta:
        db_table = "mobile_app_config"
        verbose_name = "Mobile App Config"
        verbose_name_plural = "Mobile App Configs"

    def __str__(self):
        return f"MobileAppConfig({self.platform}: {self.min_supported_version}-{self.latest_version})"

    def clean(self):
        """Validate semver format and min <= latest ordering."""
        super().clean()
        errors = {}

        min_ver = parse_semver(self.min_supported_version)
        if min_ver is None:
            errors["min_supported_version"] = (
                "Must be valid semver format (MAJOR.MINOR.PATCH)."
            )

        latest_ver = parse_semver(self.latest_version)
        if latest_ver is None:
            errors["latest_version"] = (
                "Must be valid semver format (MAJOR.MINOR.PATCH)."
            )

        if min_ver and latest_ver and min_ver > latest_ver:
            errors["min_supported_version"] = (
                "min_supported_version cannot exceed latest_version."
            )

        if errors:
            raise ValidationError(errors)
