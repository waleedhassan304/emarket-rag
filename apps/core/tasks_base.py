"""Reusable Celery task base classes for Pulse."""
import logging
import time
import uuid

from celery import Task
from django.core.cache import cache

logger = logging.getLogger("celery.tasks")


class PulseBaseTask(Task):
    """Base task: structured logging + correlation_id propagation."""

    abstract = True

    def before_start(self, task_id, args, kwargs):
        self._start_time = time.monotonic()
        self._correlation_id = kwargs.pop("correlation_id", None) or str(uuid.uuid4())
        logger.info(
            "Task started",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "correlation_id": self._correlation_id,
            },
        )

    def on_success(self, retval, task_id, args, kwargs):
        duration_ms = int((time.monotonic() - self._start_time) * 1000)
        logger.info(
            "Task completed",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "correlation_id": self._correlation_id,
                "duration_ms": duration_ms,
            },
        )

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        duration_ms = int((time.monotonic() - self._start_time) * 1000)
        logger.error(
            "Task failed",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "correlation_id": self._correlation_id,
                "duration_ms": duration_ms,
                "exception_type": type(exc).__name__,
                "exception_message": str(exc),
            },
            exc_info=True,
        )


class RetryableTask(PulseBaseTask):
    """Task with exponential backoff retry and DLQ fallback."""

    abstract = True
    autoretry_for = (Exception,)
    retry_backoff = True
    retry_backoff_max = 600  # 10 minutes max delay
    retry_jitter = True
    max_retries = 3

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """On permanent failure (retries exhausted), write to DLQ."""
        super().on_failure(exc, task_id, args, kwargs, einfo)

        from apps.core.models import FailedTask
        FailedTask.objects.create(
            task_name=self.name,
            task_id=task_id,
            args=list(args) if args else [],
            kwargs=dict(kwargs) if kwargs else {},
            exception_type=type(exc).__name__,
            exception_message=str(exc),
            traceback=str(einfo),
            queue=self.request.delivery_info.get("routing_key", "default"),
            retries_exhausted=self.request.retries,
            correlation_id=getattr(self, "_correlation_id", ""),
        )


class PeriodicTask(PulseBaseTask):
    """Periodic task with concurrency lock and execution tracking."""

    abstract = True
    _lock_timeout = 300  # 5 minutes default lock

    def before_start(self, task_id, args, kwargs):
        super().before_start(task_id, args, kwargs)
        lock_key = f"periodic_lock:{self.name}"
        acquired = cache.add(lock_key, task_id, self._lock_timeout)
        if not acquired:
            logger.warning(
                "Periodic task skipped — lock held",
                extra={"task_name": self.name, "task_id": task_id},
            )
            raise self.retry(countdown=0, max_retries=0)  # Skip without retry

    def on_success(self, retval, task_id, args, kwargs):
        super().on_success(retval, task_id, args, kwargs)
        lock_key = f"periodic_lock:{self.name}"
        cache.delete(lock_key)

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        super().on_failure(exc, task_id, args, kwargs, einfo)
        lock_key = f"periodic_lock:{self.name}"
        cache.delete(lock_key)
