"""Property tests for AuditLogMixin."""
import hashlib
import uuid

import pytest
from django.utils import timezone

from apps.core.models import AuditLog


@pytest.mark.django_db
class TestAuditLog:
    """Test AuditLog model directly."""

    def test_create_audit_log_entry(self):
        """Verify audit log entry can be created with all fields."""
        obj_id = uuid.uuid4()
        log = AuditLog.objects.create(
            action=AuditLog.ACTION_CREATE,
            model_name="TestModel",
            object_id=obj_id,
            actor_hash=hashlib.sha256(b"user123").hexdigest(),
        )
        assert log.action == "create"
        assert log.model_name == "TestModel"
        assert log.object_id == obj_id
        assert log.actor_hash is not None
        assert log.timestamp is not None
        assert log.timestamp.tzinfo is not None  # timezone-aware

    def test_update_action_logged(self):
        """Verify update action log entry."""
        obj_id = uuid.uuid4()
        log = AuditLog.objects.create(
            action=AuditLog.ACTION_UPDATE,
            model_name="TestModel",
            object_id=obj_id,
        )
        assert log.action == "update"

    def test_delete_action_logged(self):
        """Verify delete action log entry."""
        obj_id = uuid.uuid4()
        log = AuditLog.objects.create(
            action=AuditLog.ACTION_DELETE,
            model_name="TestModel",
            object_id=obj_id,
        )
        assert log.action == "delete"

    def test_null_actor_allowed(self):
        """Verify NULL actor when no authenticated user."""
        log = AuditLog.objects.create(
            action=AuditLog.ACTION_CREATE,
            model_name="TestModel",
            object_id=uuid.uuid4(),
        )
        assert log.actor_hash is None

    def test_actor_hash_format(self):
        """Verify actor hash is SHA-256 format."""
        actor_id = uuid.uuid4()
        expected = hashlib.sha256(str(actor_id).encode()).hexdigest()
        log = AuditLog.objects.create(
            action=AuditLog.ACTION_CREATE,
            model_name="TestModel",
            object_id=uuid.uuid4(),
            actor_hash=expected,
        )
        assert len(log.actor_hash) == 64
        assert log.actor_hash == expected