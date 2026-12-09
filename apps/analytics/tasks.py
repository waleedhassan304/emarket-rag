"""Analytics Celery tasks: periodic analytics templates."""
import logging

from celery import shared_task

from apps.core.tasks_base import PeriodicTask

logger = logging.getLogger("celery.tasks")


@shared_task(base=PeriodicTask, bind=True, name="analytics.tasks.compute_analytics")
def compute_analytics(self):
    """Compute hourly analytics aggregations."""
    logger.info("compute_analytics: stub execution")
    return {"status": "stub", "computed": 0}


@shared_task(base=PeriodicTask, bind=True, name="analytics.tasks.refresh_savings_dashboard")
def refresh_savings_dashboard(self):
    """Refresh savings dashboard materialized data."""
    logger.info("refresh_savings_dashboard: stub execution")
    return {"status": "stub", "refreshed": True}
