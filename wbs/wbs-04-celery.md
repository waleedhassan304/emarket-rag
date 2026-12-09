# WBS-04: Celery & Celery Beat

**Scope**: Celery worker configuration, Celery Beat periodic scheduler (database-backed), Redis broker setup, dead letter queue (DLQ) pattern, Flower monitoring, retry/error handling, and task templates.

---

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Broker | Redis 7+ | Already in the stack for caching. Reduces service count. Sufficient for projected scale. |
| Result Backend | Redis | Same instance as broker. Results auto-expire after 24h. |
| Beat Scheduler | `django-celery-beat` (database-backed) | Allows dynamic schedule management via Django Admin. No restart needed to add/modify periodic tasks. |
| Serializer | JSON | Safer than pickle. Interoperable. Debuggable. |
| Concurrency model | Prefork (default) | CPU-bound AI/parsing tasks. Gevent only for I/O-bound workers if needed later. |

---

## 1. Celery Core Setup

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 1.1 | Install Celery dependencies | `celery[redis]>=5.4`, `django-celery-beat>=2.6`, `django-celery-results>=2.5`, `flower>=2.0` | WBS-01 1.2 | 5m |
| 1.2 | Create `pulse/celery.py` | Celery app instance. Auto-discover tasks from all installed apps. Configure from Django settings with `CELERY_` prefix. | 1.1 | 20m |
| 1.3 | Update `pulse/__init__.py` | Import celery app: `from .celery import app as celery_app; __all__ = ('celery_app',)` | 1.2 | 2m |
| 1.4 | Add `django_celery_beat` to `INSTALLED_APPS` | Enables database-backed periodic task scheduler | 1.1 | 2m |
| 1.5 | Add `django_celery_results` to `INSTALLED_APPS` | Stores task results in the database for debugging | 1.1 | 2m |
| 1.6 | Run migrations | `python manage.py migrate django_celery_beat django_celery_results` | 1.4, 1.5 | 2m |

### `pulse/celery.py`
```python
import os
from celery import Celery
from celery.signals import task_failure, task_retry

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'pulse.settings.development')

app = Celery('pulse')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

# Global error handler
@task_failure.connect
def handle_task_failure(sender=None, task_id=None, exception=None, 
                         args=None, kwargs=None, traceback=None, **kw):
    """Log all task failures to structured logging and Sentry."""
    import logging
    logger = logging.getLogger('celery.failures')
    logger.error(
        f"Task {sender.name}[{task_id}] failed: {exception}",
        extra={
            'task_name': sender.name,
            'task_id': task_id,
            'args': args,
            'kwargs': kwargs,
        },
        exc_info=True,
    )
```

---

## 2. Celery Settings (in `base.py`)

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 2.1 | Broker settings | `CELERY_BROKER_URL` from env (default: `redis://redis:6379/0`) | 1.2 | 5m |
| 2.2 | Result backend | `CELERY_RESULT_BACKEND = 'django-db'` (stores in DB for queryability) | 1.5 | 5m |
| 2.3 | Serialization | `CELERY_TASK_SERIALIZER = 'json'`, `CELERY_RESULT_SERIALIZER = 'json'`, `CELERY_ACCEPT_CONTENT = ['json']` | — | 5m |
| 2.4 | Timezone | `CELERY_TIMEZONE = 'UTC'`, `CELERY_ENABLE_UTC = True` | — | 2m |
| 2.5 | Task execution limits | `CELERY_TASK_SOFT_TIME_LIMIT = 300` (5 min), `CELERY_TASK_TIME_LIMIT = 600` (10 min hard kill), `CELERY_TASK_ACKS_LATE = True` (re-queue on worker crash), `CELERY_WORKER_PREFETCH_MULTIPLIER = 1` (one task at a time for fairness) | — | 10m |
| 2.6 | Retry defaults | `CELERY_TASK_DEFAULT_RETRY_DELAY = 60`, `CELERY_TASK_MAX_RETRIES = 3` | — | 5m |
| 2.7 | Worker concurrency | `CELERY_WORKER_CONCURRENCY = 8` (override per environment) | — | 5m |
| 2.8 | Beat scheduler | `CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'` | 1.4 | 5m |
| 2.9 | Task routes (queues) | Define named queues: `default`, `ai_processing`, `notifications`, `scheduled_jobs`, `analytics`. Route tasks to appropriate queues. | — | 15m |

### Task Queue Routes
```python
CELERY_TASK_ROUTES = {
    # AI processing — separate queue for resource-heavy tasks
    'ai_service.tasks.*': {'queue': 'ai_processing'},
    
    # Notifications — separate to prevent notification delays
    'notification.tasks.*': {'queue': 'notifications'},
    
    # Scheduled jobs — Beat-triggered periodic tasks
    'scheduler.tasks.*': {'queue': 'scheduled_jobs'},
    
    # Analytics — low priority, can be delayed
    'analytics.tasks.*': {'queue': 'analytics'},
    
    # Everything else
    '*': {'queue': 'default'},
}
```

---

## 3. Task Base Classes

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 3.1 | `PulseBaseTask` | Custom Celery `Task` subclass. Adds: structured logging, correlation_id propagation, execution time tracking, automatic Sentry error reporting. | 1.2 | 30m |
| 3.2 | `RetryableTask` | Extends `PulseBaseTask`. Adds: exponential backoff retry (`retry_backoff=True`, `retry_backoff_max=600`, `retry_jitter=True`). After max retries: log to DLQ table. | 3.1 | 20m |
| 3.3 | `PeriodicTask` base | Extends `PulseBaseTask`. Adds: execution tracking (last_run, duration, success/failure count), concurrency lock (prevent overlapping runs). | 3.1 | 20m |

### PulseBaseTask
```python
from celery import Task
import time
import logging
import uuid

logger = logging.getLogger('celery.tasks')

class PulseBaseTask(Task):
    """Base task with structured logging and error handling."""
    
    abstract = True
    
    def before_start(self, task_id, args, kwargs):
        self._start_time = time.monotonic()
        self._correlation_id = kwargs.pop('correlation_id', str(uuid.uuid4()))
        logger.info(
            f"Task started: {self.name}",
            extra={
                'task_id': task_id,
                'correlation_id': self._correlation_id,
                'task_name': self.name,
            }
        )
    
    def on_success(self, retval, task_id, args, kwargs):
        duration = time.monotonic() - self._start_time
        logger.info(
            f"Task completed: {self.name} ({duration:.2f}s)",
            extra={
                'task_id': task_id,
                'correlation_id': self._correlation_id,
                'duration_ms': int(duration * 1000),
            }
        )
    
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        duration = time.monotonic() - self._start_time
        logger.error(
            f"Task failed: {self.name} ({duration:.2f}s) - {exc}",
            extra={
                'task_id': task_id,
                'correlation_id': self._correlation_id,
                'duration_ms': int(duration * 1000),
            },
            exc_info=True,
        )
```

---

## 4. Dead Letter Queue (DLQ)

Per ADR-007: Failed jobs after 3 retries move to a dead letter queue for monitoring.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 4.1 | Create `FailedTask` model | `id` UUID PK, `task_name`, `task_id`, `args` JSON, `kwargs` JSON, `exception_type`, `exception_message`, `traceback` TEXT, `queue`, `retries_exhausted` int, `correlation_id`, `created_at`, `resolved_at` nullable, `resolved_by` FK nullable | 3.2 | 15m |
| 4.2 | DLQ handler | On `RetryableTask` max retries exceeded: create `FailedTask` record. Send alert notification (email/Slack webhook). | 4.1 | 20m |
| 4.3 | DLQ admin interface | Django Admin: list failed tasks with filters (task_name, queue, resolved status, date range). Admin actions: retry task, mark as resolved. | 4.1 | 20m |
| 4.4 | DLQ API endpoint | `GET /api/v1/admin/failed-tasks/` — platform_admin only. List, filter, retry, resolve. | 4.1 | 20m |
| 4.5 | DLQ monitoring metric | Celery Beat task: every 5 minutes, check unresolved DLQ count. If > 10: send P2 alert. | 4.1 | 10m |

---

## 5. Celery Beat — Periodic Tasks

Per spec: SchedulerService handles cron-based triggers.

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 5.1 | Configure Beat in Django Admin | Add periodic tasks via `django_celery_beat.PeriodicTask` model. Schedule via Admin UI. | 1.6 | 10m |
| 5.2 | Create seed periodic tasks | Data migration that creates the default periodic tasks: | 5.1 | 20m |

### Default Periodic Tasks

| Task | Schedule | Queue | Description |
|------|----------|-------|-------------|
| `scheduler.tasks.activate_scheduled_intents` | Every 60 seconds | `scheduled_jobs` | Check for intents due for activation (per spec Section 6.2) |
| `scheduler.tasks.expire_offers` | Every 60 seconds | `scheduled_jobs` | Mark expired offers (expires_at <= NOW()) |
| `scheduler.tasks.expire_delivery_radius_overrides` | Every 5 minutes | `scheduled_jobs` | Null expired delivery radius overrides on brand_locations |
| `scheduler.tasks.trigger_renewal_scans` | Daily at 02:00 UTC | `scheduled_jobs` | Trigger subscription renewal scan 3 days before next_renewal_date |
| `scheduler.tasks.hard_delete_soft_deleted` | Daily at 03:00 UTC | `scheduled_jobs` | Remove soft-deleted records older than 30 days (per ADR-008) |
| `scheduler.tasks.compute_analytics` | Hourly at :05 | `analytics` | Aggregate signal/transaction metrics |
| `analytics.tasks.refresh_savings_dashboard` | Daily at 04:00 UTC | `analytics` | Recompute annual savings for all consumers |
| `core.tasks.health_check_external_services` | Every 5 minutes | `default` | Check Stripe, Ably/Pusher, AI provider health |
| `core.tasks.dlq_monitor` | Every 5 minutes | `default` | Check DLQ count and alert if threshold exceeded |

---

## 6. Example Task Templates

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 6.1 | `core/tasks.py` — sample health check task | Demonstrates `PulseBaseTask` usage | 3.1 | 10m |
| 6.2 | `scheduler/tasks.py` — sample periodic task | Demonstrates `PeriodicTask` with concurrency lock | 3.3 | 15m |
| 6.3 | `ai_service/tasks.py` — sample retryable task | Demonstrates `RetryableTask` with exponential backoff and DLQ | 3.2 | 15m |
| 6.4 | `notification/tasks.py` — sample notification task | Demonstrates fire-and-forget task pattern | 3.1 | 10m |

### Sample Task
```python
# scheduler/tasks.py
from celery import shared_task
from core.tasks_base import PeriodicTask

@shared_task(base=PeriodicTask, bind=True, name='scheduler.activate_scheduled_intents')
def activate_scheduled_intents(self):
    """
    Activate scheduled intents due for processing.
    Runs every 60 seconds via Celery Beat.
    Per spec Section 6.2: checks intents WHERE status='scheduled'
    AND (scheduled_at - lead_time_mins * INTERVAL '1 minute') <= NOW()
    """
    from intent.models import Intent
    from django.utils import timezone
    from django.db.models import F, ExpressionWrapper, DateTimeField
    from datetime import timedelta
    
    due_intents = Intent.objects.filter(
        status='scheduled',
        deleted_at__isnull=True,
    ).annotate(
        activation_time=ExpressionWrapper(
            F('scheduled_at') - F('lead_time_mins') * timedelta(minutes=1),
            output_field=DateTimeField()
        )
    ).filter(
        activation_time__lte=timezone.now()
    )
    
    activated_count = 0
    for intent in due_intents:
        intent.status = 'active'
        intent.save(update_fields=['status', 'updated_at'])
        # Enqueue AI parse job
        parse_intent.delay(intent_id=str(intent.id))
        activated_count += 1
    
    return {'activated': activated_count}
```

---

## 7. Redis Broker Configuration

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 7.1 | Redis container in Docker Compose | Image: `redis:7-alpine`. Port: 6379. Volume: `pulse_redis_data`. | WBS-05 | 5m |
| 7.2 | Redis configuration | `maxmemory 512mb`, `maxmemory-policy allkeys-lru`, `appendonly yes` (AOF persistence for queue durability) | 7.1 | 10m |
| 7.3 | Separate Redis databases | DB 0: Celery broker, DB 1: Celery results, DB 2: Django cache, DB 3: Session store. OR use separate Redis instances in production. | 7.1 | 5m |
| 7.4 | Redis health check | Docker health check: `redis-cli ping` | 7.1 | 5m |

### Redis `redis.conf`
```
maxmemory 512mb
maxmemory-policy allkeys-lru
appendonly yes
appendfsync everysec
save 900 1
save 300 10
save 60 10000
```

---

## 8. Flower Monitoring

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 8.1 | Flower container in Docker Compose | Image: `mher/flower:2.0`. Port: 5555. Connect to Redis broker. | 7.1 | 10m |
| 8.2 | Flower authentication | Basic auth: `--basic-auth=admin:$FLOWER_PASSWORD`. In production: behind Nginx with IP allowlist. | 8.1 | 10m |
| 8.3 | Flower configuration | `--broker_api=redis://redis:6379/0`, `--persistent=True`, `--db=flower.db`, `--max_tasks=10000` | 8.1 | 5m |

---

## 9. Docker Compose Services

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 9.1 | Celery worker service | Same Django image. Command: `celery -A pulse worker -l info -c 8 -Q default,ai_processing,notifications,scheduled_jobs,analytics`. Depends on: Redis, PostgreSQL. | 1.2 | 10m |
| 9.2 | Celery Beat service | Same Django image. Command: `celery -A pulse beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler`. Depends on: Redis, PostgreSQL. **Single instance only** (Beat must not run as multiple replicas). | 1.2 | 10m |
| 9.3 | Flower service | See 8.1-8.3. | 8.1 | 5m |

### Docker Compose Snippet
```yaml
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
      replicas: 1  # MUST be exactly 1

  flower:
    image: mher/flower:2.0
    command: celery --broker=redis://redis:6379/0 flower --port=5555
    ports:
      - "5555:5555"
    depends_on:
      - redis
    restart: unless-stopped
```

---

## 10. Tests

| # | Task | Details | Depends On | Est. |
|---|------|---------|-----------|------|
| 10.1 | Test Celery configuration | Verify `celery.py` loads correctly, auto-discovers tasks from all apps, settings apply correctly | 1.2 | 2h |
| 10.2 | Test task execution | Use `CELERY_TASK_ALWAYS_EAGER = True` in test settings. Submit each task type (base, retryable, periodic), verify execution, return values, logging | 3.1 | 3h |
| 10.3 | Test retry behaviour | Submit tasks that fail with various exceptions. Verify exponential backoff timing (1s, 2s, 4s). Verify DLQ entry after max retries. Verify DLQ alert triggers. Test retry with jitter. | 3.2, 4.1 | 4h |
| 10.4 | Test periodic task registration | Verify all 9 default periodic tasks registered. Verify schedules match spec. Test dynamic schedule modification via Admin. | 5.2 | 2h |
| 10.5 | Test concurrency lock | Submit overlapping periodic tasks. Verify only one runs. Test lock release on failure. Test lock timeout. | 3.3 | 3h |
| 10.6 | Test DLQ admin & API | Test DLQ admin filters, retry action, resolve action. Test API endpoint (list, filter, retry, resolve). Test authorization (platform_admin only). | 4.3, 4.4 | 3h |
| 10.7 | Test queue routing | Verify tasks route to correct queues. Test that AI tasks go to `ai_processing`, notifications to `notifications`, etc. | 2.9 | 2h |
| 10.8 | Integration test — full Docker stack | Full Docker Compose: submit a task via Django view → verify Celery worker picks it up → verify result stored in DB → verify Flower shows the task → verify Beat triggers periodic tasks on schedule | 9.1-9.3 | 4h |
| 10.9 | Redis broker resilience test | Test worker behaviour when Redis is temporarily unavailable. Test reconnection. Test message persistence with AOF. | 7.1-7.4 | 3h |
| 10.10 | Load test — task throughput | Submit 1000 tasks concurrently. Measure throughput, latency, worker utilisation. Verify no tasks lost. | All | 4h |
| 10.11 | Code review & documentation | Review all task code, retry logic, DLQ handling. Document task creation guide for developers. Write Celery troubleshooting runbook. | All | 4h |

---

## Summary

| Phase | Tasks | Estimated Time |
|-------|-------|---------------|
| Core setup & settings | 1.1–1.6, 2.1–2.9 | 1 day |
| Task base classes & DLQ | 3.1–3.3, 4.1–4.5 | 1 day |
| Beat, templates & Redis | 5.1–5.2, 6.1–6.4, 7.1–7.4 | 0.5 day |
| Flower & Docker services | 8.1–8.3, 9.1–9.3 | 0.5 day |
| Unit & integration tests | 10.1–10.7 | 1.5 days |
| Load & resilience tests | 10.8–10.10 | 1 day |
| Code review & docs | 10.11 | 0.5 day |
| **Total** | **53 tasks** | **~6 days (5–7 days)** |
