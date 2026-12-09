# Celery Async Tasks

## Overview

Pulse LMS uses Celery for asynchronous task processing with Redis as the message broker. The system includes a Dead Letter Queue (DLQ) for failed task management, priority-based queue routing, and periodic task scheduling via `django-celery-beat`.

## Configuration

- **Broker**: Redis (`redis://redis:6379/0`)
- **Result Backend**: `django-celery-results` (stored in PostgreSQL)
- **Scheduler**: `django_celery_beat.schedulers:DatabaseScheduler`
- **Worker Concurrency**: 8 (configurable via `CELERY_WORKER_CONCURRENCY`)
- **Task Serializer**: JSON
- **Timezone**: UTC

## Queue Architecture

| Queue | Purpose | Priority |
|-------|---------|----------|
| default | General tasks | Normal |
| ai_processing | AI/ML inference tasks | Low |
| notifications | Email, push, SMS delivery | High |
| scheduled_jobs | Periodic/cron tasks | Normal |
| analytics | Reporting and metrics | Low |

## Task Base Classes

| Class | Purpose |
|-------|---------|
| `PulseBaseTask` | Base task with structured logging and error capture |
| `RetryableTask` | Auto-retry with exponential backoff (max 3 retries) |
| `PeriodicTask` | Base for scheduled tasks with run tracking |

## Dead Letter Queue (DLQ)

Failed tasks are captured in the `FailedTask` model with:
- Task name, args, kwargs, exception traceback
- Queue name, retry count
- Resolution status (resolved_at, resolved_by)

### DLQ API Endpoints
- `GET /health/admin/failed-tasks/` — List failed tasks (filterable)
- `POST /health/admin/failed-tasks/{id}/retry/` — Re-enqueue a failed task
- `POST /health/admin/failed-tasks/{id}/resolve/` — Mark as resolved

## Task Templates

Located in each app's `tasks.py`:
- `apps/core/tasks.py` — Health check, cleanup tasks
- `apps/scheduler/tasks.py` — Periodic job execution
- `apps/ai_service/tasks.py` — AI processing pipeline
- `apps/notification/tasks.py` — Notification delivery
- `apps/analytics/tasks.py` — Metrics aggregation

## Docker Services

- **celery-worker**: Processes tasks from all 5 queues
- **celery-beat**: Schedules periodic tasks (single replica)
- **flower**: Web UI for monitoring at `http://localhost:5555`

## Monitoring

Access Flower at `http://localhost:5555` with credentials from `.env`:
- `FLOWER_USER` (default: admin)
- `FLOWER_PASSWORD` (default: admin)
