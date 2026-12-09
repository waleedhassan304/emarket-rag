# Requirements Document

## Introduction

Configure Celery worker infrastructure with Redis as the message broker, Celery Beat as the database-backed periodic scheduler, a dead letter queue (DLQ) pattern for failed task management, Flower for monitoring, and reusable task base classes with structured logging, retry logic, and concurrency guards. This provides the asynchronous task execution layer that all Pulse services depend on for background processing (AI parsing, notifications, scheduled jobs, analytics).

**Spec ID:** wbs-04-celery
**Date:** 2025-07-14
**Status:** Draft

### Affected Services

- common (task base classes, DLQ model, settings)
- core (health check tasks, DLQ monitor)
- scheduler (periodic tasks)
- ai_service (retryable task templates)
- notification (fire-and-forget task templates)
- analytics (analytics tasks)

### User Stories

- As a platform developer, I want a configured Celery worker infrastructure, so that I can offload long-running operations (AI parsing, notifications, analytics) to background tasks without blocking API responses.
- As a platform developer, I want reusable task base classes with structured logging and correlation ID propagation, so that I can trace async task execution through the system.
- As a platform developer, I want a retryable task class with exponential backoff, so that transient failures recover automatically without manual intervention.
- As a platform admin, I want a dead letter queue that captures permanently failed tasks, so that I can investigate, resolve, or retry them without data loss.
- As a platform admin, I want periodic tasks managed via Django Admin (database-backed scheduler), so that I can add or modify schedules without restarting services.
- As a platform admin, I want Flower monitoring with authentication, so that I can observe worker health, task throughput, and queue depths in real time.
- As a DevOps engineer, I want Docker Compose services for celery-worker, celery-beat, and flower, so that the full async stack runs locally with a single `docker compose up`.

### Scope

#### In Scope

- Celery app configuration (`pulse/celery.py`, `pulse/__init__.py`)
- All Celery settings in `pulse/settings/base.py`
- Task base classes (PulseBaseTask, RetryableTask, PeriodicTask)
- FailedTask model and DLQ handler logic
- DLQ Django Admin interface
- DLQ API endpoint (platform_admin only)
- DLQ monitoring periodic task
- Data migration seeding 9 default periodic tasks
- Redis configuration file and Docker volume
- Flower Docker service with basic auth
- Docker Compose services: celery-worker, celery-beat, flower
- Example/template tasks for each base class

#### Out of Scope

- Actual business logic implementation for the 9 periodic tasks (those are in their respective WBS items)
- Production Redis clustering or Sentinel configuration
- Celery multi-worker scaling per queue (production concern)
- Gevent/eventlet concurrency pools (future optimization)
- Sentry integration (covered by WBS-06 observability)
- CI/CD pipeline changes
- Production Nginx proxy for Flower

### Dependencies

- WBS-01: Django project scaffolding (project structure must exist)
- WBS-02: Database & migrations (PostgreSQL must be configured for django_celery_results and django_celery_beat tables)
- WBS-03: RBAC (platform_admin role must exist for DLQ API authorization)
- Redis 7+ (already present in docker-compose.yml)
- Python packages: `celery[redis]>=5.4`, `django-celery-beat>=2.6`, `django-celery-results>=2.5`, `flower>=2.0`

### References

- #[[file:wbs/wbs-04-celery.md]] — Full WBS document with design decisions and implementation details
- #[[file:docker-compose.yml]] — Existing Docker Compose with Redis service
- #[[file:requirements.txt]] — Current Python dependencies (celery already listed)

## Glossary

- **Celery_App**: The Celery application instance configured for the Pulse Django project
- **Settings**: The Django settings module containing Celery configuration
- **PulseBaseTask**: The base task class providing structured logging and correlation ID propagation
- **RetryableTask**: A task class extending PulseBaseTask with exponential backoff retry logic
- **PeriodicTask**: A task class extending PulseBaseTask with concurrency locking and execution metadata tracking
- **FailedTask**: The Django model storing permanently failed tasks in the dead letter queue
- **DLQ_Admin**: The Django Admin interface for managing failed tasks
- **DLQ_API**: The REST API endpoint for programmatic access to failed tasks
- **DLQ_Monitor**: A periodic task that checks unresolved failed task counts and triggers alerts
- **Beat_Scheduler**: The Celery Beat scheduler using django_celery_beat's DatabaseScheduler
- **Seed_Migration**: A Django data migration that creates default periodic task schedules
- **Periodic_Tasks**: The collection of scheduled tasks managed via Django Admin
- **Redis_Container**: The Docker container running Redis as the Celery message broker
- **Redis_Config**: The Redis server configuration for memory, persistence, and database separation
- **Redis_Setup**: The logical separation of Redis databases for different purposes
- **Flower_Container**: The Docker container running Flower for Celery monitoring
- **Flower_Config**: The Flower configuration for authentication and task history
- **Celery_Worker_Service**: The Docker Compose service running Celery workers
- **Celery_Beat_Service**: The Docker Compose service running Celery Beat scheduler
- **Flower_Service**: The Docker Compose service running Flower monitoring
- **Django_Project**: The Pulse Django project configuration
- **Core_Tasks**: The task module in the core app containing health check and DLQ monitor tasks
- **Scheduler_Tasks**: The task module in the scheduler app containing periodic task implementations
- **AI_Service_Tasks**: The task module in the ai_service app containing retryable task implementations
- **Notification_Tasks**: The task module in the notification app containing fire-and-forget task implementations

## Requirements

### Requirement 1: Celery Core Setup

**User Story:** As a platform developer, I want Celery configured and auto-discovering tasks from all Django apps, so that any app can define background tasks.

#### Acceptance Criteria

1. THE Celery_App SHALL load configuration from Django settings using the `CELERY_` namespace prefix.
2. THE Celery_App SHALL auto-discover task modules from all installed Django apps.
3. WHEN a task failure occurs, THE Celery_App SHALL log the failure with task name, task ID, args, kwargs, and traceback to structured logging.
4. THE Django_Project SHALL include `django_celery_beat` and `django_celery_results` in INSTALLED_APPS.
5. WHEN `pulse/__init__.py` is imported, THE Celery_App SHALL be available as `celery_app`.

### Requirement 2: Celery Settings

**User Story:** As a platform developer, I want sensible default Celery settings, so that tasks execute reliably with proper timeouts, serialization, and queue routing.

#### Acceptance Criteria

1. THE Settings SHALL configure the broker URL from the `CELERY_BROKER_URL` environment variable with a default of `redis://redis:6379/0`.
2. THE Settings SHALL configure the result backend as `django-db` for queryability.
3. THE Settings SHALL set JSON as the task serializer, result serializer, and sole accepted content type.
4. THE Settings SHALL set the timezone to UTC with `CELERY_ENABLE_UTC = True`.
5. THE Settings SHALL set a soft time limit of 300 seconds and a hard time limit of 600 seconds per task.
6. THE Settings SHALL enable late acknowledgement (`CELERY_TASK_ACKS_LATE = True`) so tasks re-queue on worker crash.
7. THE Settings SHALL set worker prefetch multiplier to 1 for fair task distribution.
8. THE Settings SHALL set default retry delay to 60 seconds and max retries to 3.
9. THE Settings SHALL set worker concurrency to 8, overridable by environment variable.
10. THE Settings SHALL configure the Beat scheduler as `django_celery_beat.schedulers:DatabaseScheduler`.
11. THE Settings SHALL define task queue routes for five named queues: `default`, `ai_processing`, `notifications`, `scheduled_jobs`, and `analytics`.

### Requirement 3: Task Base Classes

**User Story:** As a platform developer, I want reusable task base classes, so that all tasks share consistent logging, error handling, and execution patterns.

#### Acceptance Criteria

1. THE PulseBaseTask SHALL log task start events with task_id, task_name, and correlation_id.
2. THE PulseBaseTask SHALL log task completion events with task_id, correlation_id, and execution duration in milliseconds.
3. THE PulseBaseTask SHALL log task failure events with task_id, correlation_id, execution duration, and exception details.
4. WHEN a correlation_id is not provided in task kwargs, THE PulseBaseTask SHALL generate a new UUID as correlation_id.
5. THE RetryableTask SHALL retry failed tasks with exponential backoff (`retry_backoff=True`), a maximum backoff of 600 seconds, and jitter enabled.
6. WHEN a RetryableTask exhausts maximum retries, THE RetryableTask SHALL create a FailedTask record in the dead letter queue.
7. THE PeriodicTask SHALL track execution metadata: last_run timestamp, duration, and success/failure count.
8. THE PeriodicTask SHALL acquire a concurrency lock before execution to prevent overlapping runs of the same periodic task.
9. IF a PeriodicTask cannot acquire the concurrency lock, THEN THE PeriodicTask SHALL skip execution and log a warning.

### Requirement 4: Dead Letter Queue (DLQ)

**User Story:** As a platform admin, I want permanently failed tasks captured in a queryable DLQ, so that I can investigate failures and retry or resolve them.

#### Acceptance Criteria

1. THE FailedTask model SHALL store: id (UUID PK), task_name, task_id, args (JSON), kwargs (JSON), exception_type, exception_message, traceback (TEXT), queue, retries_exhausted (int), correlation_id, created_at, resolved_at (nullable), and resolved_by (FK to user, nullable).
2. THE DLQ_Admin SHALL display failed tasks with filters for task_name, queue, resolved status, and date range.
3. THE DLQ_Admin SHALL provide admin actions to retry a failed task and to mark a task as resolved.
4. THE DLQ_API SHALL expose a `GET /api/v1/admin/failed-tasks/` endpoint restricted to platform_admin role.
5. THE DLQ_API SHALL support list, filter, retry, and resolve operations on failed tasks.
6. THE DLQ_Monitor task SHALL run every 5 minutes and check the count of unresolved failed tasks.
7. IF the unresolved DLQ count exceeds 10, THEN THE DLQ_Monitor SHALL trigger a P2 alert.

### Requirement 5: Celery Beat Periodic Tasks

**User Story:** As a platform admin, I want default periodic tasks seeded via data migration, so that scheduled operations run automatically after deployment.

#### Acceptance Criteria

1. THE Beat_Scheduler SHALL use `django_celery_beat.schedulers:DatabaseScheduler` for database-backed schedule management.
2. THE Seed_Migration SHALL create 9 default periodic tasks with the following schedules:
   - `scheduler.tasks.activate_scheduled_intents` — every 60 seconds, queue `scheduled_jobs`
   - `scheduler.tasks.expire_offers` — every 60 seconds, queue `scheduled_jobs`
   - `scheduler.tasks.expire_delivery_radius_overrides` — every 5 minutes, queue `scheduled_jobs`
   - `scheduler.tasks.trigger_renewal_scans` — daily at 02:00 UTC, queue `scheduled_jobs`
   - `scheduler.tasks.hard_delete_soft_deleted` — daily at 03:00 UTC, queue `scheduled_jobs`
   - `scheduler.tasks.compute_analytics` — hourly at :05, queue `analytics`
   - `analytics.tasks.refresh_savings_dashboard` — daily at 04:00 UTC, queue `analytics`
   - `core.tasks.health_check_external_services` — every 5 minutes, queue `default`
   - `core.tasks.dlq_monitor` — every 5 minutes, queue `default`
3. THE Periodic_Tasks SHALL be manageable (create, modify, delete, enable/disable) via Django Admin without requiring service restarts.

### Requirement 6: Redis Broker Configuration

**User Story:** As a DevOps engineer, I want Redis configured as the Celery broker with AOF persistence, so that queued tasks survive Redis restarts.

#### Acceptance Criteria

1. THE Redis_Container SHALL use the `redis:7-alpine` image with a persistent volume.
2. THE Redis_Config SHALL set `maxmemory 512mb` with `allkeys-lru` eviction policy.
3. THE Redis_Config SHALL enable AOF persistence with `appendonly yes` and `appendfsync everysec`.
4. THE Redis_Setup SHALL use separate databases: DB 0 for Celery broker, DB 1 for Celery results, DB 2 for Django cache, DB 3 for session store.
5. THE Redis_Container SHALL include a health check using `redis-cli ping`.

### Requirement 7: Flower Monitoring

**User Story:** As a platform admin, I want Flower monitoring with basic authentication, so that I can observe Celery worker status and task execution.

#### Acceptance Criteria

1. THE Flower_Container SHALL connect to the Redis broker and expose the monitoring UI on port 5555.
2. THE Flower_Container SHALL require basic authentication with credentials from environment variables.
3. THE Flower_Config SHALL enable persistent task history storage with a maximum of 10000 tasks.

### Requirement 8: Docker Compose Services

**User Story:** As a DevOps engineer, I want celery-worker, celery-beat, and flower as Docker Compose services, so that the full async stack runs with the development environment.

#### Acceptance Criteria

1. THE Celery_Worker_Service SHALL use the same Django image and consume from all five queues (default, ai_processing, notifications, scheduled_jobs, analytics).
2. THE Celery_Worker_Service SHALL depend on Redis and PostgreSQL health checks before starting.
3. THE Celery_Beat_Service SHALL run as exactly 1 replica to prevent duplicate schedule execution.
4. THE Celery_Beat_Service SHALL use the DatabaseScheduler and depend on Redis and PostgreSQL health checks.
5. THE Flower_Service SHALL depend on the Redis service and expose port 5555.
6. THE Celery_Worker_Service SHALL have a memory limit of 2GB.

### Requirement 9: Task Templates

**User Story:** As a platform developer, I want example task implementations for each base class, so that I have a reference pattern for creating new tasks.

#### Acceptance Criteria

1. THE Core_Tasks module SHALL contain a health check task demonstrating PulseBaseTask usage.
2. THE Scheduler_Tasks module SHALL contain a periodic task demonstrating PeriodicTask with concurrency lock.
3. THE AI_Service_Tasks module SHALL contain a retryable task demonstrating RetryableTask with exponential backoff and DLQ fallback.
4. THE Notification_Tasks module SHALL contain a fire-and-forget task demonstrating PulseBaseTask for non-critical operations.
