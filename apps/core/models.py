"""Core abstract models for Pulse platform."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class UUIDModel(models.Model):
    """Abstract model with UUID primary key."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(models.Model):
    """Abstract model with created_at and updated_at timestamps."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteManager(models.Manager):
    """Manager that filters out soft-deleted records."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class SoftDeleteModel(models.Model):
    """Abstract model with soft delete support."""

    deleted_at = models.DateTimeField(null=True, blank=True, default=None)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True

    def soft_delete(self):
        """Mark record as deleted."""
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])

    def restore(self):
        """Restore a soft-deleted record."""
        self.deleted_at = None
        self.save(update_fields=["deleted_at"])


class BaseModel(UUIDModel, TimeStampedModel, SoftDeleteModel):
    """Base model for all Pulse entities."""

    class Meta:
        abstract = True
        ordering = ["-created_at"]

import hashlib

from django.db.models.signals import post_delete, post_save


class AuditLog(models.Model):
    """Concrete model for audit logging."""

    ACTION_CREATE = "create"
    ACTION_UPDATE = "update"
    ACTION_DELETE = "delete"
    ACTION_CHOICES = [
        (ACTION_CREATE, "Create"),
        (ACTION_UPDATE, "Update"),
        (ACTION_DELETE, "Delete"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    model_name = models.CharField(max_length=255)
    object_id = models.UUIDField()
    actor_hash = models.CharField(max_length=64, null=True, blank=True)
    timestamp = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["model_name", "object_id"]),
            models.Index(fields=["timestamp"]),
        ]

    def __str__(self):
        return f"{self.action} {self.model_name} {self.object_id}"


class AuditLogMixin:
    """Mixin that auto-logs create/update/delete to AuditLog."""

    @classmethod
    def _get_actor_hash(cls, instance):
        """Get SHA-256 hash of actor ID from _audit_user if set."""
        user = getattr(instance, "_audit_user", None)
        if user and hasattr(user, "pk") and user.pk:
            return hashlib.sha256(str(user.pk).encode()).hexdigest()
        return None

    @classmethod
    def _audit_post_save(cls, sender, instance, created, **kwargs):
        """Signal handler for post_save."""
        action = AuditLog.ACTION_CREATE if created else AuditLog.ACTION_UPDATE
        AuditLog.objects.create(
            action=action,
            model_name=sender.__name__,
            object_id=instance.pk,
            actor_hash=cls._get_actor_hash(instance),
        )

    @classmethod
    def _audit_post_delete(cls, sender, instance, **kwargs):
        """Signal handler for post_delete."""
        AuditLog.objects.create(
            action=AuditLog.ACTION_DELETE,
            model_name=sender.__name__,
            object_id=instance.pk,
            actor_hash=cls._get_actor_hash(instance),
        )

    @classmethod
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if not getattr(cls, "_meta", None) or getattr(cls._meta, "abstract", False):
            return
        post_save.connect(cls._audit_post_save, sender=cls)
        post_delete.connect(cls._audit_post_delete, sender=cls)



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
        null=True,
        blank=True,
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
