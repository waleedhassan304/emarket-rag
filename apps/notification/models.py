"""Notification models for Pulse platform.

Includes FCMDevice model for push notification device registry (WBS-08).
"""
from django.conf import settings
from django.db import models

from apps.core.models import BaseModel


class FCMDevice(BaseModel):
    """Firebase Cloud Messaging device registration.

    Maps users to their mobile device push tokens for FCM notifications.
    Supports token migration (when a token moves between users) and
    org-scoping via brand_account FK.
    """

    DEVICE_IOS = "ios"
    DEVICE_ANDROID = "android"
    DEVICE_TYPE_CHOICES = [
        (DEVICE_IOS, "iOS"),
        (DEVICE_ANDROID, "Android"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="fcm_devices",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="fcm_devices",
        help_text="Organization scoping for multi-tenancy.",
    )
    device_id = models.CharField(
        max_length=255,
        help_text="Unique device identifier from client (e.g., IDFV or Android ID).",
    )
    fcm_token = models.CharField(
        max_length=4096,
        db_index=True,
        help_text="Firebase registration token for push delivery.",
    )
    device_type = models.CharField(
        max_length=10,
        choices=DEVICE_TYPE_CHOICES,
        help_text="Mobile platform type.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Deactivated on InvalidRegistration or token migration.",
    )

    class Meta:
        db_table = "notification_fcm_device"
        unique_together = [("user", "device_id")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"FCMDevice({self.device_type}:{self.device_id[:8]})"
