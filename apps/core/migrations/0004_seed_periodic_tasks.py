"""Seed default periodic tasks for Celery Beat."""
import json

from django.db import migrations


def seed_periodic_tasks(apps, schema_editor):
    """Create default periodic task schedules."""
    IntervalSchedule = apps.get_model("django_celery_beat", "IntervalSchedule")
    CrontabSchedule = apps.get_model("django_celery_beat", "CrontabSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    # Interval schedules
    every_60s, _ = IntervalSchedule.objects.get_or_create(every=60, period="seconds")
    every_5min, _ = IntervalSchedule.objects.get_or_create(every=5, period="minutes")

    # Crontab schedules
    daily_0200, _ = CrontabSchedule.objects.get_or_create(
        minute="0", hour="2", day_of_week="*", day_of_month="*", month_of_year="*",
    )
    daily_0300, _ = CrontabSchedule.objects.get_or_create(
        minute="0", hour="3", day_of_week="*", day_of_month="*", month_of_year="*",
    )
    daily_0400, _ = CrontabSchedule.objects.get_or_create(
        minute="0", hour="4", day_of_week="*", day_of_month="*", month_of_year="*",
    )
    hourly_05, _ = CrontabSchedule.objects.get_or_create(
        minute="5", hour="*", day_of_week="*", day_of_month="*", month_of_year="*",
    )

    tasks = [
        {
            "name": "Activate Scheduled Intents",
            "task": "scheduler.tasks.activate_scheduled_intents",
            "interval": every_60s,
            "kwargs": json.dumps({}),
            "queue": "scheduled_jobs",
        },
        {
            "name": "Expire Offers",
            "task": "scheduler.tasks.expire_offers",
            "interval": every_60s,
            "kwargs": json.dumps({}),
            "queue": "scheduled_jobs",
        },
        {
            "name": "Expire Delivery Radius Overrides",
            "task": "scheduler.tasks.expire_delivery_radius_overrides",
            "interval": every_5min,
            "kwargs": json.dumps({}),
            "queue": "scheduled_jobs",
        },
        {
            "name": "Trigger Renewal Scans",
            "task": "scheduler.tasks.trigger_renewal_scans",
            "crontab": daily_0200,
            "kwargs": json.dumps({}),
            "queue": "scheduled_jobs",
        },
        {
            "name": "Hard Delete Soft Deleted",
            "task": "scheduler.tasks.hard_delete_soft_deleted",
            "crontab": daily_0300,
            "kwargs": json.dumps({}),
            "queue": "scheduled_jobs",
        },
        {
            "name": "Compute Analytics",
            "task": "analytics.tasks.compute_analytics",
            "crontab": hourly_05,
            "kwargs": json.dumps({}),
            "queue": "analytics",
        },
        {
            "name": "Refresh Savings Dashboard",
            "task": "analytics.tasks.refresh_savings_dashboard",
            "crontab": daily_0400,
            "kwargs": json.dumps({}),
            "queue": "analytics",
        },
        {
            "name": "Health Check External Services",
            "task": "core.tasks.health_check_external_services",
            "interval": every_5min,
            "kwargs": json.dumps({}),
            "queue": "default",
        },
        {
            "name": "DLQ Monitor",
            "task": "core.tasks.dlq_monitor",
            "interval": every_5min,
            "kwargs": json.dumps({}),
            "queue": "default",
        },
    ]

    for task_def in tasks:
        PeriodicTask.objects.get_or_create(
            task=task_def["task"],
            defaults=task_def,
        )


def reverse_seed(apps, schema_editor):
    """Remove seeded periodic tasks."""
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    task_names = [
        "scheduler.tasks.activate_scheduled_intents",
        "scheduler.tasks.expire_offers",
        "scheduler.tasks.expire_delivery_radius_overrides",
        "scheduler.tasks.trigger_renewal_scans",
        "scheduler.tasks.hard_delete_soft_deleted",
        "analytics.tasks.compute_analytics",
        "analytics.tasks.refresh_savings_dashboard",
        "core.tasks.health_check_external_services",
        "core.tasks.dlq_monitor",
    ]
    PeriodicTask.objects.filter(task__in=task_names).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_failedtask_dlq"),
        ("django_celery_beat", "0018_improve_crontab_helptext"),
    ]

    operations = [
        migrations.RunPython(seed_periodic_tasks, reverse_seed),
    ]
