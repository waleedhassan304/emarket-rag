"""Identity signals for token revocation on security events.

Feature: wbs-08-mobile-web-api

Handles:
- Password change: revoke all refresh tokens + deactivate trusted devices
"""
import logging

from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver

logger = logging.getLogger("pulse.auth")


@receiver(pre_save, sender="identity.User")
def track_password_change(sender, instance, **kwargs):
    """Track whether the password field changed by comparing pre/post hash.

    Stores the old password hash on the instance for comparison in post_save.
    """
    if instance.pk:
        try:
            old_user = sender.objects.get(pk=instance.pk)
            instance._password_changed = old_user.password != instance.password
        except sender.DoesNotExist:
            instance._password_changed = False
    else:
        instance._password_changed = False


@receiver(post_save, sender="identity.User")
def revoke_tokens_on_password_change(sender, instance, created, **kwargs):
    """Revoke all refresh tokens and deactivate trusted devices on password change.

    Triggered by post_save on User when the password hash has changed.
    Skips newly created users (no tokens to revoke).
    """
    if created:
        return

    if not getattr(instance, "_password_changed", False):
        return

    user = instance

    # Revoke all outstanding refresh tokens
    try:
        from rest_framework_simplejwt.token_blacklist.models import (
            BlacklistedToken,
            OutstandingToken,
        )

        outstanding_tokens = OutstandingToken.objects.filter(user=user)
        for token in outstanding_tokens:
            BlacklistedToken.objects.get_or_create(token=token)

        token_count = outstanding_tokens.count()
        if token_count > 0:
            logger.info(
                "Password change: blacklisted %d refresh tokens for user_id=%s",
                token_count,
                user.pk,
            )
    except ImportError:
        logger.warning(
            "Token blacklist app not available — skipping token revocation "
            "for user_id=%s",
            user.pk,
        )

    # Deactivate all trusted devices
    from apps.identity.models import TrustedDevice

    deactivated = TrustedDevice.objects.filter(
        user=user, is_active=True
    ).update(is_active=False)

    if deactivated > 0:
        logger.info(
            "Password change: deactivated %d trusted devices for user_id=%s",
            deactivated,
            user.pk,
        )
