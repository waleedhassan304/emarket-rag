"""Celery configuration for Pulse project."""
import os

from celery import Celery
from celery.signals import task_failure

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pulse.settings.development")

app = Celery("pulse")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@task_failure.connect
def handle_task_failure(sender=None, task_id=None, exception=None,
                        args=None, kwargs=None, traceback=None, **kw):
    """Log all task failures with structured metadata."""
    import logging
    logger = logging.getLogger("celery.failures")
    logger.error(
        f"Task {sender.name}[{task_id}] failed: {exception}",
        extra={
            "task_name": sender.name,
            "task_id": task_id,
            "args": args,
            "kwargs": kwargs,
        },
        exc_info=True,
    )
