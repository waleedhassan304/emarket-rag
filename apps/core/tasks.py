"""Core Celery tasks: health check and DLQ monitor."""
import logging

from celery import shared_task

from apps.core.tasks_base import PeriodicTask, PulseBaseTask

logger = logging.getLogger("celery.tasks")


@shared_task(base=PulseBaseTask, bind=True, name="core.tasks.health_check_external_services")
def health_check_external_services(self):
    """Ping external services and log health status."""
    results = {}
    from django.core.cache import cache
    try:
        cache.set("health_check", "ok", 10)
        results["redis"] = "healthy"
    except Exception as e:
        results["redis"] = f"unhealthy: {e}"
    return results


@shared_task(base=PeriodicTask, bind=True, name="core.tasks.dlq_monitor")
def dlq_monitor(self):
    """Check unresolved DLQ count and trigger P2 alert if threshold exceeded."""
    from apps.core.models import FailedTask
    count = FailedTask.objects.filter(resolved_at__isnull=True).count()
    if count > 10:
        logger.warning(
            "DLQ threshold exceeded",
            extra={"unresolved_count": count, "alert_level": "P2"},
        )
    return {"unresolved_count": count, "alert_triggered": count > 10}
