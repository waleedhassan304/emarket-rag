"""Register the periodic catalog ingestion schedule (django_celery_beat).

Data migration that creates a ``PeriodicTask`` row for the
``ai_service.tasks.scheduled_catalog_ingestion`` beat entry, driven by the
``DatabaseScheduler`` (see ``CELERY_BEAT_SCHEDULER`` in settings). Uses an
every-6-hours ``IntervalSchedule`` for catalog freshness. Idempotent via
``get_or_create`` so re-applying is safe; the reverse removes the row.
"""

from django.db import migrations

PERIODIC_TASK_NAME = "catalog-ingestion-scheduled"
CELERY_TASK_PATH = "ai_service.tasks.scheduled_catalog_ingestion"
INTERVAL_EVERY = 6
INTERVAL_PERIOD = "hours"


def create_periodic_task(apps, schema_editor):
    IntervalSchedule = apps.get_model("django_celery_beat", "IntervalSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    schedule, _ = IntervalSchedule.objects.get_or_create(
        every=INTERVAL_EVERY,
        period=INTERVAL_PERIOD,
    )

    PeriodicTask.objects.get_or_create(
        name=PERIODIC_TASK_NAME,
        defaults={
            "task": CELERY_TASK_PATH,
            "interval": schedule,
            "enabled": True,
            "description": "Periodic delta catalog batch ingestion into the Vertex index.",
        },
    )


def remove_periodic_task(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(name=PERIODIC_TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("ai_service", "0001_initial"),
        ("django_celery_beat", "__latest__"),
    ]

    operations = [
        migrations.RunPython(create_periodic_task, remove_periodic_task),
    ]
