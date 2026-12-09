"""Identity Celery tasks: brand onboarding email dispatch."""
import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from apps.core.tasks_base import RetryableTask

logger = logging.getLogger("celery.tasks")


@shared_task(
    base=RetryableTask,
    bind=True,
    name="identity.tasks.send_brand_otp_email",
    max_retries=3,
)
def send_brand_otp_email(self, user_id: str, otp: str):
    """Send OTP credentials to a newly registered brand owner.

    Dispatched async on the 'notifications' queue so the registration
    response is not blocked by SMTP latency.
    """
    from apps.identity.models import User

    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        logger.error(
            "send_brand_otp_email: user not found",
            extra={"user_id": user_id},
        )
        return {"status": "failed", "reason": "user_not_found"}

    send_mail(
        subject="Your Pulse Platform Credentials",
        message=(
            f"Welcome to Pulse!\n\n"
            f"Username: {user.username}\n"
            f"One-Time Password: {otp}\n\n"
            f"Please log in and reset your password to complete onboarding."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )

    logger.info(
        "send_brand_otp_email: sent successfully",
        extra={"user_id": user_id, "email": user.email},
    )
    return {"status": "sent", "user_id": user_id}
