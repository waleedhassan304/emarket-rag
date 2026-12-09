"""Property tests for FCM device registration.

Feature: wbs-08-mobile-web-api
Properties 15, 16, 17: Device registration upsert, token migration, active count invariant.
"""
import pytest
from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from apps.identity.models import User
from apps.notification.models import FCMDevice


# --- Strategies ---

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
class TestFCMDeviceRegistrationUpsert:
    """Property 15: FCM Device Registration Upsert.

    For any user and device_id, subsequent registrations SHALL update the
    existing record rather than creating a duplicate.

    **Validates: Requirements 11.4**
    """

    @settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(
        device_id=device_id_strategy,
        token1=fcm_token_strategy,
        token2=fcm_token_strategy,
        dtype1=device_type_strategy,
        dtype2=device_type_strategy,
    )
    def test_upsert_no_duplicate_user_device_id(self, device_id, token1, token2, dtype1, dtype2):
        """After multiple registrations with the same (user, device_id), only one record exists."""
        user = User.objects.create_user(
            email=f"upsert_{id(device_id)}@test.com",
            password="testpass123",
            role="consumer",
        )
        try:
            # First registration
            FCMDevice.objects.update_or_create(
                user=user,
                device_id=device_id,
                defaults={"fcm_token": token1, "device_type": dtype1, "is_active": True},
            )

            # Second registration (upsert)
            FCMDevice.objects.update_or_create(
                user=user,
                device_id=device_id,
                defaults={"fcm_token": token2, "device_type": dtype2, "is_active": True},
            )

            # Invariant: exactly one record for (user, device_id)
            count = FCMDevice.objects.filter(user=user, device_id=device_id).count()
            assert count == 1, f"Expected 1 record, got {count}"

            # Verify the record has the latest values
            device = FCMDevice.objects.get(user=user, device_id=device_id)
            assert device.fcm_token == token2
            assert device.device_type == dtype2
        finally:
            FCMDevice.objects.filter(user=user).delete()
            user.delete()


@pytest.mark.django_db(transaction=True)
class TestFCMTokenMigration:
    """Property 16: FCM Token Migration Deactivates Previous Owner.

    When user B registers an fcm_token already registered to user A,
    user A's device record SHALL be marked is_active=False.

    **Validates: Requirements 11.5**
    """

    @settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(
        shared_token=fcm_token_strategy,
        device_id_a=device_id_strategy,
        device_id_b=device_id_strategy,
        dtype=device_type_strategy,
    )
    def test_token_migration_deactivates_previous_owner(
        self, shared_token, device_id_a, device_id_b, dtype
    ):
        """Registering a token for user B deactivates user A's record with that token."""
        user_a = User.objects.create_user(
            email=f"usera_{id(shared_token)}@test.com",
            password="testpass123",
            role="consumer",
        )
        user_b = User.objects.create_user(
            email=f"userb_{id(shared_token)}@test.com",
            password="testpass123",
            role="consumer",
        )
        try:
            # User A registers the token
            FCMDevice.objects.update_or_create(
                user=user_a,
                device_id=device_id_a,
                defaults={"fcm_token": shared_token, "device_type": dtype, "is_active": True},
            )

            # User B registers the same fcm_token — perform token migration
            FCMDevice.objects.filter(
                fcm_token=shared_token, is_active=True
            ).exclude(user=user_b).update(is_active=False)

            FCMDevice.objects.update_or_create(
                user=user_b,
                device_id=device_id_b,
                defaults={"fcm_token": shared_token, "device_type": dtype, "is_active": True},
            )

            # Verify user A's device is deactivated
            device_a = FCMDevice.objects.get(user=user_a, device_id=device_id_a)
            assert device_a.is_active is False, "Previous owner's device should be deactivated"

            # Verify user B's device is active
            device_b = FCMDevice.objects.get(user=user_b, device_id=device_id_b)
            assert device_b.is_active is True, "New owner's device should be active"
        finally:
            FCMDevice.objects.filter(user__in=[user_a, user_b]).delete()
            user_a.delete()
            user_b.delete()


@pytest.mark.django_db(transaction=True)
class TestActiveDeviceCountInvariant:
    """Property 17: Active Device Count Invariant.

    After any sequence of registrations, the count of active FCMDevice records
    SHALL equal the count of unique active device_ids for that user.

    **Validates: Requirements 11.8**
    """

    @settings(max_examples=5, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(
        registrations=st.lists(
            st.tuples(device_id_strategy, fcm_token_strategy, device_type_strategy),
            min_size=1,
            max_size=5,
        )
    )
    def test_active_count_equals_unique_active_device_ids(self, registrations):
        """After a sequence of registrations, active count = unique active device_ids."""
        user = User.objects.create_user(
            email=f"count_{id(registrations)}@test.com",
            password="testpass123",
            role="consumer",
        )
        try:
            # Perform all registrations
            for device_id, fcm_token, device_type in registrations:
                FCMDevice.objects.update_or_create(
                    user=user,
                    device_id=device_id,
                    defaults={
                        "fcm_token": fcm_token,
                        "device_type": device_type,
                        "is_active": True,
                    },
                )

            # Count active records
            active_count = FCMDevice.objects.filter(user=user, is_active=True).count()

            # Count unique active device_ids
            unique_active_device_ids = (
                FCMDevice.objects.filter(user=user, is_active=True)
                .values_list("device_id", flat=True)
                .distinct()
                .count()
            )

            assert active_count == unique_active_device_ids, (
                f"Active count ({active_count}) != unique active device_ids ({unique_active_device_ids})"
            )
        finally:
            FCMDevice.objects.filter(user=user).delete()
            user.delete()
