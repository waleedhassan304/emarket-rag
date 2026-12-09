"""Notification Celery tasks: fire-and-forget templates."""
import logging

from celery import shared_task

from apps.core.tasks_base import PulseBaseTask, RetryableTask

logger = logging.getLogger("celery.tasks")


@shared_task(base=PulseBaseTask, bind=True, name="notification.tasks.send_notification")
def send_notification(self, user_id: str, message: str, channel: str = "email"):
    """Send a notification via the specified channel.

    This is a template task demonstrating PulseBaseTask for non-critical
    fire-and-forget operations.
    """
    logger.info(
        "send_notification: stub execution",
        extra={"user_id": user_id, "channel": channel},
    )
    return {"status": "stub", "sent": True}


@shared_task(
    base=RetryableTask,
    bind=True,
    name="notification.tasks.send_push_notification",
    max_retries=3,
    autoretry_for=(),
)
def send_push_notification(self, user_id: str, title: str, body: str, data: dict | None = None):
    """Dispatch push notification to all active FCMDevice records for a user.

    Routed to 'notifications' queue. Retries 3x with exponential backoff
    (60, 120, 240) on transient Firebase errors.
    """
    from apps.notification.apps import _push_enabled

    # Input validation
    if len(title) > 100:
        logger.warning(
            "send_push_notification: title exceeds 100 chars, truncating",
            extra={"user_id": user_id},
        )
        title = title[:100]

    if len(body) > 1024:
        logger.warning(
            "send_push_notification: body exceeds 1024 chars, truncating",
            extra={"user_id": user_id},
        )
        body = body[:1024]

    if data and len(data) > 10:
        logger.warning(
            "send_push_notification: data exceeds 10 keys, truncating",
            extra={"user_id": user_id},
        )
        data = dict(list(data.items())[:10])

    # Check if push is enabled
    if not _push_enabled:
        logger.info(
            "send_push_notification: push disabled, skipping",
            extra={"user_id": user_id},
        )
        return {"status": "skipped", "reason": "push_disabled"}

    # Look up user
    from apps.identity.models import User

    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        logger.warning(
            "send_push_notification: user not found",
            extra={"user_id": user_id},
        )
        return {"status": "skipped", "reason": "user_not_found"}

    # Get active devices
    from apps.notification.models import FCMDevice

    devices = FCMDevice.objects.filter(user=user, is_active=True)
    if not devices.exists():
        logger.info(
            "send_push_notification: no active devices",
            extra={"user_id": user_id},
        )
        return {"status": "skipped", "reason": "no_active_devices"}

    # Dispatch to each device
    from firebase_admin import messaging
    from firebase_admin.exceptions import InvalidArgumentError

    results = {"sent": 0, "failed": 0, "deactivated": 0}

    for device in devices:
        message = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data=data or {},
            token=device.fcm_token,
        )
        try:
            messaging.send(message)
            results["sent"] += 1
        except (messaging.UnregisteredError, InvalidArgumentError):
            # InvalidRegistration / NotRegistered — deactivate device
            device.is_active = False
            device.save(update_fields=["is_active"])
            results["deactivated"] += 1
            logger.info(
                "send_push_notification: device deactivated (invalid registration)",
                extra={"device_id": device.device_id, "user_id": user_id},
            )
        except Exception as exc:
            # Transient error — retry with backoff
            results["failed"] += 1
            backoff_schedule = [60, 120, 240]
            retry_num = self.request.retries
            countdown = backoff_schedule[retry_num] if retry_num < len(backoff_schedule) else 240
            logger.warning(
                "send_push_notification: transient error, retrying",
                extra={
                    "device_id": device.device_id,
                    "user_id": user_id,
                    "retry": retry_num,
                    "error": str(exc),
                },
            )
            raise self.retry(exc=exc, countdown=countdown)

    return results
