# Design: Celery Worker Infrastructure

**Spec ID:** wbs-04-celery
**Date:** 2025-07-14
**Status:** Draft

## Overview

This design implements the full Celery async task infrastructure for Pulse: app configuration, settings, reusable task base classes with structured logging and correlation ID propagation, a dead letter queue (DLQ) for permanently failed tasks, Celery Beat database-backed scheduling with seed data, Redis broker configuration with AOF persistence, Flower monitoring, and Docker Compose services for the local dev stack.

All task base classes live in `apps/core/tasks_base.py`. The DLQ model lives in `apps/core/models.py`. Task modules in each app (`core`, `scheduler`, `ai_service`, `notification`, `analytics`) contain template tasks demonstrating each base class pattern.

## Database Changes

### New Model: `FailedTask` (DLQ)

**File:** `apps/core/models.py`

```python
class FailedTask(UUIDModel, TimeStampedModel):
    """Dead letter queue: stores tasks that exhausted all retries."""

    task_name = models.CharField(max_length=255, db_index=True)
    task_id = models.CharField(max_length=255, unique=True)
    args = models.JSONField(default=list)
    kwargs = models.JSONField(default=dict)
    exception_type = models.CharField(max_length=255)
    exception_message = models.TextField()
    traceback = models.TextField()
    queue = models.CharField(max_length=100, db_index=True)
    retries_exhausted = models.PositiveIntegerField(default=0)
    correlation_id = models.CharField(max_length=36, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_failed_tasks",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["task_name", "created_at"]),
            models.Index(fields=["resolved_at"]),
        ]

    def __str__(self):
        return f"{self.task_name}[{self.task_id}]"
```

**Notes:**
- Inherits `UUIDModel` (UUID PK) and `TimeStampedModel` (created_at, updated_at) from existing base models.
- Does NOT use `SoftDeleteModel` — failed tasks should be permanently deletable after resolution.
- `resolved_by` FK to `identity.User` via `settings.AUTH_USER_MODEL`.

### Third-Party Models (via migrations)

- `django_celery_beat`: `PeriodicTask`, `IntervalSchedule`, `CrontabSchedule`, `SolarSchedule`, `ClockedSchedule`
- `django_celery_results`: `TaskResult`, `GroupResult`, `ChordCounter`

These are created by running `python manage.py migrate` after adding the apps to `INSTALLED_APPS`.

### Data Migration: Seed Periodic Tasks

**File:** `apps/core/migrations/XXXX_seed_periodic_tasks.py`

A data migration that creates 9 default `django_celery_beat.PeriodicTask` entries with their associated `IntervalSchedule` or `CrontabSchedule` records:

| Task Name | Schedule Type | Schedule | Queue |
|-----------|--------------|----------|-------|
| `scheduler.tasks.activate_scheduled_intents` | Interval | every 60s | `scheduled_jobs` |
| `scheduler.tasks.expire_offers` | Interval | every 60s | `scheduled_jobs` |
| `scheduler.tasks.expire_delivery_radius_overrides` | Interval | every 5 min | `scheduled_jobs` |
| `scheduler.tasks.trigger_renewal_scans` | Crontab | 0 2 * * * (daily 02:00 UTC) | `scheduled_jobs` |
| `scheduler.tasks.hard_delete_soft_deleted` | Crontab | 0 3 * * * (daily 03:00 UTC) | `scheduled_jobs` |
| `scheduler.tasks.compute_analytics` | Crontab | 5 * * * * (hourly at :05) | `analytics` |
| `analytics.tasks.refresh_savings_dashboard` | Crontab | 0 4 * * * (daily 04:00 UTC) | `analytics` |
| `core.tasks.health_check_external_services` | Interval | every 5 min | `default` |
| `core.tasks.dlq_monitor` | Interval | every 5 min | `default` |

## API Changes

### DLQ Admin API

**File:** `apps/core/views.py`, `apps/core/urls.py`, `apps/core/serializers.py`

| Method | URL | Description | Permission |
|--------|-----|-------------|------------|
| GET | `/api/v1/admin/failed-tasks/` | List failed tasks (paginated, filterable) | `platform_admin` role |
| GET | `/api/v1/admin/failed-tasks/{id}/` | Retrieve single failed task | `platform_admin` role |
| POST | `/api/v1/admin/failed-tasks/{id}/retry/` | Re-enqueue a failed task | `platform_admin` role |
| POST | `/api/v1/admin/failed-tasks/{id}/resolve/` | Mark as resolved | `platform_admin` role |

**Serializer:** `FailedTaskSerializer`
- All fields read-only except `resolve` action which sets `resolved_at` and `resolved_by`.
- Filters: `task_name`, `queue`, `resolved` (boolean), `created_at__gte`, `created_at__lte`.

**Retry logic:**
```python
def retry_failed_task(failed_task, user):
    """Re-enqueue a failed task from the DLQ."""
    from celery import current_app
    current_app.send_task(
        failed_task.task_name,
        args=failed_task.args,
        kwargs=failed_task.kwargs,
        queue=failed_task.queue,
    )
    failed_task.resolved_at = timezone.now()
    failed_task.resolved_by = user
    failed_task.save(update_fields=["resolved_at", "resolved_by", "updated_at"])
```

## Celery Tasks

### DLQ Monitor Task

**File:** `apps/core/tasks.py`

```python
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
```

### Health Check Task

**File:** `apps/core/tasks.py`

```python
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
```

## Integration Changes

No external service integrations in this WBS. Flower connects to Redis internally.

## Permissions & Auth

- DLQ API endpoint restricted to `platform_admin` role using existing RBAC permission check from `apps/rbac`.
- Flower uses basic auth via environment variables (`FLOWER_USER`, `FLOWER_PASSWORD`).
- No new permission classes needed — reuse `IsPlatformAdmin` from `apps/core/permissions.py`.

## Backend Changes

### New File: `apps/core/tasks_base.py`

Contains the three reusable task base classes.

```python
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
```

### RetryableTask

```python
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
```

### PeriodicTask

```python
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
```

### Celery App Configuration Update

**File:** `pulse/celery.py`

```python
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
```

### Settings Changes

**File:** `pulse/settings/base.py`

Replace existing Celery settings block with the full configuration:

```python
# =============================================================================
# Celery Configuration
# =============================================================================
CELERY_BROKER_URL = get_env("CELERY_BROKER_URL", "redis://redis:6379/0", required=False)
CELERY_RESULT_BACKEND = "django-db"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_ENABLE_UTC = True

# Execution limits
CELERY_TASK_SOFT_TIME_LIMIT = 300   # 5 min soft limit
CELERY_TASK_TIME_LIMIT = 600        # 10 min hard kill
CELERY_TASK_ACKS_LATE = True        # Re-queue on worker crash
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # Fair distribution

# Retry defaults
CELERY_TASK_DEFAULT_RETRY_DELAY = 60
CELERY_TASK_MAX_RETRIES = 3

# Worker
CELERY_WORKER_CONCURRENCY = int(get_env("CELERY_WORKER_CONCURRENCY", "8", required=False))

# Beat scheduler
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Task queue routes
CELERY_TASK_ROUTES = {
    "ai_service.tasks.*": {"queue": "ai_processing"},
    "notification.tasks.*": {"queue": "notifications"},
    "scheduler.tasks.*": {"queue": "scheduled_jobs"},
    "analytics.tasks.*": {"queue": "analytics"},
}
CELERY_TASK_DEFAULT_QUEUE = "default"
```

**INSTALLED_APPS additions:**
```python
# Third party (add after existing third-party apps)
"django_celery_beat",
"django_celery_results",
```

### Redis Database Allocation

| DB | Purpose | Environment Variable |
|----|---------|---------------------|
| 0 | Celery broker | `CELERY_BROKER_URL=redis://redis:6379/0` |
| 1 | Django cache | `REDIS_URL=redis://redis:6379/1` |
| 2 | Reserved (future) | — |
| 3 | Session store (future) | — |

**Note:** Since we're using `django-db` as the result backend (stored in PostgreSQL via `django_celery_results` for queryability), there's no need for a Redis results DB. The `.env.example` will be updated: `CELERY_BROKER_URL=redis://redis:6379/0`, `REDIS_URL=redis://redis:6379/1`.

### Redis Configuration File

**New File:** `docker/redis/redis.conf`

```
# Redis configuration for Pulse development
maxmemory 512mb
maxmemory-policy allkeys-lru
appendonly yes
appendfsync everysec
save 900 1
save 300 10
save 60 10000
```

### Docker Compose Changes

**File:** `docker-compose.yml`

Add three new services and update existing Redis service:

```yaml
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    volumes:
      - pulse_redis_data:/data
      - ./docker/redis/redis.conf:/usr/local/etc/redis/redis.conf
    command: redis-server /usr/local/etc/redis/redis.conf
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5

  celery-worker:
    build: .
    command: celery -A pulse worker -l info -c 8 -Q default,ai_processing,notifications,scheduled_jobs,analytics
    volumes:
      - .:/app
    env_file: .env
    depends_on:
      redis:
        condition: service_healthy
      postgres:
        condition: service_healthy
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 2G

  celery-beat:
    build: .
    command: celery -A pulse beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
    volumes:
      - .:/app
    env_file: .env
    depends_on:
      redis:
        condition: service_healthy
      postgres:
        condition: service_healthy
    restart: unless-stopped
    deploy:
      replicas: 1

  flower:
    image: mher/flower:2.0
    command: >
      celery
      --broker=redis://redis:6379/0
      flower
      --port=5555
      --basic-auth=${FLOWER_USER:-admin}:${FLOWER_PASSWORD:-admin}
      --persistent=True
      --db=/data/flower.db
      --max-tasks=10000
    ports:
      - "5555:5555"
    volumes:
      - pulse_flower_data:/data
    depends_on:
      redis:
        condition: service_healthy
    restart: unless-stopped
```

**Volumes (add to existing volumes block):**
```yaml
volumes:
  pulse_postgres_data:
  pulse_redis_data:
  pulse_flower_data:
```

### Environment Variables (additions to `.env.example`)

```
# Celery
CELERY_BROKER_URL=redis://redis:6379/0
CELERY_WORKER_CONCURRENCY=8

# Flower
FLOWER_USER=admin
FLOWER_PASSWORD=admin
```

### Dependencies (additions to `requirements.txt`)

```
# Celery ecosystem
django-celery-beat>=2.6,<3.0
django-celery-results>=2.5,<3.0
flower>=2.0,<3.0
```

Note: `celery[redis]>=5.4` and `redis>=5.0` are already in requirements.txt. Update `celery>=5.4` to `celery[redis]>=5.4` to include the Redis transport dependency.

### DLQ Admin Interface

**File:** `apps/core/admin.py`

```python
from django.contrib import admin
from django.utils import timezone

from apps.core.models import FailedTask


@admin.register(FailedTask)
class FailedTaskAdmin(admin.ModelAdmin):
    list_display = ["task_name", "task_id", "queue", "exception_type", "created_at", "resolved_at"]
    list_filter = ["task_name", "queue", "exception_type"]
    search_fields = ["task_id", "task_name", "correlation_id"]
    readonly_fields = [
        "task_name", "task_id", "args", "kwargs", "exception_type",
        "exception_message", "traceback", "queue", "retries_exhausted",
        "correlation_id", "created_at", "resolved_at", "resolved_by",
    ]
    actions = ["retry_tasks", "resolve_tasks"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("resolved_by")

    @admin.action(description="Retry selected failed tasks")
    def retry_tasks(self, request, queryset):
        from celery import current_app
        for task in queryset.filter(resolved_at__isnull=True):
            current_app.send_task(task.task_name, args=task.args, kwargs=task.kwargs, queue=task.queue)
            task.resolved_at = timezone.now()
            task.resolved_by = request.user
            task.save(update_fields=["resolved_at", "resolved_by", "updated_at"])

    @admin.action(description="Mark selected tasks as resolved")
    def resolve_tasks(self, request, queryset):
        queryset.filter(resolved_at__isnull=True).update(
            resolved_at=timezone.now(), resolved_by=request.user
        )
```

## File Change Summary

| File | Action | Description |
|------|--------|-------------|
| `pulse/celery.py` | Modify | Add `task_failure` signal handler |
| `pulse/settings/base.py` | Modify | Replace Celery settings, add INSTALLED_APPS entries |
| `apps/core/tasks_base.py` | Create | PulseBaseTask, RetryableTask, PeriodicTask classes |
| `apps/core/models.py` | Modify | Add `FailedTask` model |
| `apps/core/admin.py` | Modify | Add `FailedTaskAdmin` registration |
| `apps/core/views.py` | Modify | Add DLQ viewset |
| `apps/core/serializers.py` | Modify | Add `FailedTaskSerializer` |
| `apps/core/urls.py` | Modify | Add DLQ API routes |
| `apps/core/tasks.py` | Modify | Add health_check + dlq_monitor tasks |
| `apps/scheduler/tasks.py` | Modify | Add periodic task template |
| `apps/ai_service/tasks.py` | Create | Add retryable task template |
| `apps/notification/tasks.py` | Create | Add fire-and-forget task template |
| `apps/analytics/tasks.py` | Create | Add analytics task template |
| `apps/core/migrations/XXXX_*.py` | Create | FailedTask model + seed periodic tasks |
| `docker-compose.yml` | Modify | Add celery-worker, celery-beat, flower; update redis |
| `docker/redis/redis.conf` | Create | Redis server configuration |
| `.env.example` | Modify | Add Flower + Celery worker env vars |
| `requirements.txt` | Modify | Add django-celery-beat, django-celery-results, flower |
