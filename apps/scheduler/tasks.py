"""Scheduler Celery tasks: periodic task templates."""
import logging

from celery import shared_task

from apps.core.tasks_base import PeriodicTask

logger = logging.getLogger("celery.tasks")


@shared_task(base=PeriodicTask, bind=True, name="scheduler.tasks.activate_scheduled_intents")
def activate_scheduled_intents(self):
    """Activate intents whose scheduled start time has arrived."""
    logger.info("activate_scheduled_intents: stub execution")
    return {"status": "stub", "activated": 0}


@shared_task(base=PeriodicTask, bind=True, name="scheduler.tasks.expire_offers")
def expire_offers(self):
    """Expire offers that have passed their expiration date."""
    logger.info("expire_offers: stub execution")
    return {"status": "stub", "expired": 0}


@shared_task(base=PeriodicTask, bind=True, name="scheduler.tasks.expire_delivery_radius_overrides")
def expire_delivery_radius_overrides(self):
    """Expire temporary delivery radius overrides."""
    logger.info("expire_delivery_radius_overrides: stub execution")
    return {"status": "stub", "expired": 0}


@shared_task(base=PeriodicTask, bind=True, name="scheduler.tasks.trigger_renewal_scans")
def trigger_renewal_scans(self):
    """Scan subscriptions due for renewal and trigger renewal flow."""
    logger.info("trigger_renewal_scans: stub execution")
    return {"status": "stub", "scanned": 0}


@shared_task(base=PeriodicTask, bind=True, name="scheduler.tasks.hard_delete_soft_deleted")
def hard_delete_soft_deleted(self):
    """Hard-delete records that were soft-deleted beyond retention period."""
    logger.info("hard_delete_soft_deleted: stub execution")
    return {"status": "stub", "deleted": 0}
