"""Property tests for push notification dispatch task.

Feature: wbs-08-mobile-web-api
Property 18: Push Notification Dispatch Count.
"""
import pytest
from unittest.mock import patch

from hypothesis import given, settings, HealthCheck, assume
from hypothesis import strategies as st

from apps.identity.models import User
from apps.notification.models import FCMDevice


device_id_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters="-_"),
    min_size=1,
    max_size=32,
)

fcm_token_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N"), whitelist_characters=":_-"),
    min_size=10,
    max_size=100,
)

device_type_strategy = st.sampled_from(["ios", "android"])


@pytest.mark.django_db(transaction=True)
class TestPushNotificationDispatchCount:
    """Property 18: Push Notification Dispatch Count.

    For any user with N active FCMDevice records (N >= 1), calling
    send_push_notification SHALL attempt exactly N Firebase message dispatches.

    **Validates: Requirements 12.1**
    """

    @settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(
        devices=st.lists(
            st.tuples(device_id_strategy, fcm_token_strategy, device_type_strategy),
            min_size=1,
            max_size=4,
        )
    )
    def test_dispatch_count_equals_active_devices(self, devices):
        """N active devices -> exactly N Firebase send calls."""
        # Ensure unique device_ids
        seen_ids = set()
        unique_devices = []
        for device_id, token, dtype in devices:
            if device_id not in seen_ids:
                seen_ids.add(device_id)
                unique_devices.append((device_id, token, dtype))

        assume(len(unique_devices) >= 1)

        user = User.objects.create_user(
            email=f"push_{id(devices)}@test.com",
            password="testpass123",
            role="consumer",
        )
        try:
            # Register devices
            for device_id, fcm_token, device_type in unique_devices:
                FCMDevice.objects.create(
                    user=user,
                    device_id=device_id,
                    fcm_token=fcm_token,
                    device_type=device_type,
                    is_active=True,
                )

            expected_count = len(unique_devices)

            # Mock Firebase and _push_enabled
            with patch("apps.notification.apps._push_enabled", True), \
                 patch("firebase_admin.messaging.send") as mock_send:
                mock_send.return_value = "projects/test/messages/123"

                from apps.notification.tasks import send_push_notification

                result = send_push_notification(str(user.id), "Test Title", "Test body")

                assert mock_send.call_count == expected_count, (
                    f"Expected {expected_count} send calls, got {mock_send.call_count}"
                )
                assert result["sent"] == expected_count
        finally:
            FCMDevice.objects.filter(user=user).delete()
            user.delete()
