"""Notification views for FCM device registration.

Feature: wbs-08-mobile-web-api
"""
import logging

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.serializers import DeviceRegisterSerializer
from apps.notification.models import FCMDevice

logger = logging.getLogger("pulse.notification")


class DeviceRegisterAPIView(APIView):
    """POST /api/v1/devices/register/ — Register or update FCM device.

    JWT required. Upserts device by (user, device_id). Handles token migration
    when an fcm_token is already registered to another user.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DeviceRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        device_id = serializer.validated_data["device_id"]
        fcm_token = serializer.validated_data["fcm_token"]
        device_type = serializer.validated_data["device_type"]

        # Token migration: deactivate any OTHER user's record with this fcm_token
        FCMDevice.objects.filter(
            fcm_token=fcm_token, is_active=True
        ).exclude(user=user).update(is_active=False)

        # Populate brand_account from user's owned_brands
        brand_account = user.owned_brands.first()

        # Upsert: update existing device_id for this user, or create new
        device, created = FCMDevice.objects.update_or_create(
            user=user,
            device_id=device_id,
            defaults={
                "fcm_token": fcm_token,
                "device_type": device_type,
                "brand_account": brand_account,
                "is_active": True,
            },
        )

        return Response(
            {
                "id": str(device.id),
                "device_id": device.device_id,
                "fcm_token": device.fcm_token,
                "device_type": device.device_type,
                "is_active": device.is_active,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
