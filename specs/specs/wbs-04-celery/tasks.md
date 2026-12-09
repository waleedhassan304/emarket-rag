# Implementation Plan: Celery Worker Infrastructure

## Overview

Implement the full Celery async task infrastructure for Pulse: app configuration, settings, reusable task base classes with structured logging and correlation ID propagation, a dead letter queue (DLQ) for permanently failed tasks, Celery Beat database-backed scheduling with seed data, Redis broker configuration, Flower monitoring, and Docker Compose services. All code is Python/Django.

## Tasks

- [x] 1. Celery core configuration and settings
  - [x] 1.1 Update `pulse/settings/base.py` with full Celery configuration
    - Replace existing Celery settings block with the complete configuration from design
    - Add `django_celery_beat` and `django_celery_results` to INSTALLED_APPS
    - Configure broker URL, result backend, serialization, time limits, queue routes
    - Set Beat scheduler to `django_celery_beat.schedulers:DatabaseScheduler`
    - _Requirements: 1.1, 1.4, 2.1–2.11_

  - [x] 1.2 Update `pulse/celery.py` with task_failure signal handler
    - Add `task_failure.connect` signal handler for structured failure logging
    - Log task_name, task_id, args, kwargs, traceback on failure
    - Ensure `autodiscover_tasks()` is configured
    - _Requirements: 1.1, 1.2, 1.3_

  - [x] 1.3 Update `pulse/__init__.py` to export `celery_app`
    - Ensure `from pulse.celery import app as celery_app` is in `__init__.py`
    - Add `__all__` with `celery_app` entry
    - _Requirements: 1.5_

- [x] 2. Task base classes
  - [x] 2.1 Create `apps/core/tasks_base.py` with PulseBaseTask
    - Implement `before_start` with correlation_id generation and start logging
    - Implement `on_success` with completion logging and duration_ms
    - Implement `on_failure` with failure logging, exception details, and duration_ms
    - Mark as `abstract = True`
    - _Requirements: 3.1, 3.2, 3.3, 3.4_

  - [x] 2.2 Add RetryableTask to `apps/core/tasks_base.py`
    - Extend PulseBaseTask with `autoretry_for`, `retry_backoff`, `retry_backoff_max=600`, `retry_jitter=True`, `max_retries=3`
    - Override `on_failure` to create FailedTask record when retries exhausted
    - Mark as `abstract = True`
    - _Requirements: 3.5, 3.6_

  - [x] 2.3 Add PeriodicTask to `apps/core/tasks_base.py`
    - Extend PulseBaseTask with concurrency lock using Django cache
    - Implement lock acquisition in `before_start`, release in `on_success` and `on_failure`
    - Skip execution with warning log if lock is held
    - Track execution metadata (last_run, duration, success/failure)
    - Mark as `abstract = True`
    - _Requirements: 3.7, 3.8, 3.9_

- [x] 3. FailedTask model (DLQ)
  - [x] 3.1 Add FailedTask model to `apps/core/models.py`
    - Inherit from UUIDModel and TimeStampedModel
    - Include all fields: task_name, task_id, args, kwargs, exception_type, exception_message, traceback, queue, retries_exhausted, correlation_id, resolved_at, resolved_by
    - Add indexes on (task_name, created_at) and (resolved_at)
    - Add `resolved_by` FK to `settings.AUTH_USER_MODEL`
    - _Requirements: 4.1_

  - [x] 3.2 Generate and apply migration for FailedTask model
    - Run `python manage.py makemigrations core`
    - Verify migration file is generated correctly
    - _Requirements: 4.1_

- [x] 4. DLQ Admin interface
  - [x] 4.1 Add FailedTaskAdmin to `apps/core/admin.py`
    - Register FailedTask with list_display, list_filter, search_fields, readonly_fields
    - Add date_hierarchy on created_at
    - Implement `retry_tasks` admin action (re-enqueue via `send_task`)
    - Implement `resolve_tasks` admin action (set resolved_at and resolved_by)
    - _Requirements: 4.2, 4.3_

- [x] 5. Checkpoint - Ensure core Celery infrastructure works
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. DLQ API
  - [x] 6.1 Create `apps/core/serializers.py` with FailedTaskSerializer
    - Serialize all FailedTask fields as read-only
    - Include resolved_by as nested user representation or username
    - _Requirements: 4.4, 4.5_

  - [x] 6.2 Create DLQ ViewSet in `apps/core/views.py`
    - Implement list with pagination and filtering (task_name, queue, resolved, date range)
    - Implement retrieve for single failed task
    - Implement `retry` action (POST) — re-enqueue task and mark resolved
    - Implement `resolve` action (POST) — mark as resolved with current user
    - Restrict to `platform_admin` role using existing permission class
    - _Requirements: 4.4, 4.5_

  - [x] 6.3 Add DLQ URL routes to `apps/core/urls.py`
    - Register ViewSet at `/api/v1/admin/failed-tasks/`
    - Include retry and resolve action URLs
    - _Requirements: 4.4, 4.5_

- [x] 7. Task templates for each app
  - [x] 7.1 Create `apps/core/tasks.py` with health_check and dlq_monitor tasks
    - Implement `health_check_external_services` using PulseBaseTask — pings Redis via cache
    - Implement `dlq_monitor` using PeriodicTask — counts unresolved FailedTasks, logs P2 alert if > 10
    - _Requirements: 4.6, 4.7, 9.1_

  - [x] 7.2 Create `apps/scheduler/tasks.py` with periodic task template
    - Implement placeholder periodic task demonstrating PeriodicTask with concurrency lock
    - Add stub tasks for: activate_scheduled_intents, expire_offers, expire_delivery_radius_overrides, trigger_renewal_scans, hard_delete_soft_deleted
    - _Requirements: 9.2_

  - [x] 7.3 Create `apps/ai_service/tasks.py` with retryable task template
    - Implement placeholder retryable task demonstrating RetryableTask with exponential backoff and DLQ fallback
    - _Requirements: 9.3_

  - [x] 7.4 Create `apps/notification/tasks.py` with fire-and-forget task template
    - Implement placeholder notification task demonstrating PulseBaseTask for non-critical operations
    - _Requirements: 9.4_

  - [x] 7.5 Create `apps/analytics/tasks.py` with analytics task templates
    - Implement placeholder tasks: compute_analytics, refresh_savings_dashboard
    - _Requirements: 5.2_

- [x] 8. Celery Beat seed migration
  - [x] 8.1 Create data migration `apps/core/migrations/XXXX_seed_periodic_tasks.py`
    - Create IntervalSchedule and CrontabSchedule records
    - Create 9 PeriodicTask records referencing the correct schedules and queues
    - Include reverse migration to delete seeded tasks
    - _Requirements: 5.1, 5.2, 5.3_

- [x] 9. Checkpoint - Ensure all Django components work together
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Docker and infrastructure configuration
  - [x] 10.1 Create `docker/redis/redis.conf`
    - Set maxmemory 512mb with allkeys-lru eviction
    - Enable AOF persistence with appendfsync everysec
    - Add RDB save rules
    - _Requirements: 6.1, 6.2, 6.3_

  - [x] 10.2 Update `docker-compose.yml` with Redis config and new services
    - Update redis service to mount redis.conf and use persistent volume with healthcheck
    - Add celery-worker service (all 5 queues, 2GB memory limit, depends on redis + postgres)
    - Add celery-beat service (1 replica, DatabaseScheduler, depends on redis + postgres)
    - Add flower service (basic auth from env vars, persistent history, port 5555)
    - Add pulse_redis_data and pulse_flower_data volumes
    - _Requirements: 6.1, 6.4, 6.5, 7.1, 7.2, 7.3, 8.1–8.6_

  - [x] 10.3 Update `.env.example` with Celery and Flower environment variables
    - Add CELERY_BROKER_URL, CELERY_WORKER_CONCURRENCY
    - Add FLOWER_USER, FLOWER_PASSWORD
    - _Requirements: 2.1, 7.2_

  - [x] 10.4 Update `requirements.txt` with new dependencies
    - Add django-celery-beat>=2.6,<3.0
    - Add django-celery-results>=2.5,<3.0
    - Add flower>=2.0,<3.0
    - Update celery entry to celery[redis]>=5.4 if needed
    - _Requirements: Dependencies_

- [x] 11. Final checkpoint - Full integration verification
  - Ensure all tests pass, ask the user if questions arise.
  - Verify Docker Compose services start correctly with `docker compose config`
  - Verify all Celery tasks are discoverable

## Notes

- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- No property-based tests included — design has no Correctness Properties section (infrastructure/config feature)
- Unit tests for task base classes and DLQ logic should be added as follow-up if needed
- The 9 seeded periodic tasks are stubs — actual business logic is implemented in their respective WBS items

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.3", "10.1", "10.4"] },
    { "id": 1, "tasks": ["1.2", "2.1", "10.3"] },
    { "id": 2, "tasks": ["2.2", "2.3", "3.1"] },
    { "id": 3, "tasks": ["3.2", "4.1"] },
    { "id": 4, "tasks": ["6.1", "7.1", "7.2", "7.3", "7.4", "7.5"] },
    { "id": 5, "tasks": ["6.2", "6.3", "8.1"] },
    { "id": 6, "tasks": ["10.2"] }
  ]
}
```
