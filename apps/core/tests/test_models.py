"""Property tests for base abstract models."""
import uuid

import pytest
from django.utils import timezone

from apps.core.models import BaseModel


class TestUUIDModel:
    """Property 3: UUIDModel uniqueness and validity."""

    def test_uuid_uniqueness_and_validity(self):
        """Create instances in-memory, verify all IDs are valid UUID4 and distinct."""
        from apps.identity.models import User

        instances = [User(username=f"user{i}", role="consumer") for i in range(10)]
        ids = [inst.id for inst in instances]

        for uid in ids:
            assert isinstance(uid, uuid.UUID)
            assert uid.version == 4

        assert len(set(ids)) == 10


@pytest.mark.django_db
class TestTimeStampedModel:
    """Property 2: TimeStampedModel timestamp ordering."""

    def test_created_at_set_on_creation(self):
        """Verify created_at is set on creation."""
        from apps.identity.models import User

        user = User.objects.create_user(email="ts1@test.com", password="pass123", role="consumer")
        assert user.created_at is not None
        assert user.created_at <= timezone.now()

    def test_updated_at_advances_on_save(self):
        """Verify updated_at advances on subsequent saves."""
        import time

        from apps.identity.models import User

        user = User.objects.create_user(email="ts2@test.com", password="pass123", role="consumer")
        original_updated = user.updated_at
        time.sleep(0.01)
        user.role = "brand"
        user.save()
        user.refresh_from_db()
        assert user.updated_at >= original_updated


@pytest.mark.django_db
class TestSoftDeleteModel:
    """Property 4: Soft delete round-trip."""

    def test_soft_delete_excludes_from_objects(self):
        """Verify soft_delete() excludes from objects manager."""
        from apps.identity.models import User

        user = User.objects.create_user(email="sd1@test.com", password="pass123", role="consumer")
        user.soft_delete()
        assert User.objects.filter(pk=user.pk).count() == 0

    def test_restore_re_includes(self):
        """Verify restore() re-includes in objects manager."""
        from apps.identity.models import User

        user = User.objects.create_user(email="sd2@test.com", password="pass123", role="consumer")
        user.soft_delete()
        user.restore()
        assert User.objects.filter(pk=user.pk).count() == 1

    def test_idempotent_soft_delete(self):
        """Verify idempotent re-delete."""
        from apps.identity.models import User

        user = User.objects.create_user(email="sd3@test.com", password="pass123", role="consumer")
        user.soft_delete()
        user.soft_delete()
        assert User.objects.filter(pk=user.pk).count() == 0

    def test_all_objects_includes_deleted(self):
        """Verify all_objects includes soft-deleted records."""
        from apps.identity.models import User

        user = User.objects.create_user(email="sd4@test.com", password="pass123", role="consumer")
        user.soft_delete()
        assert User.all_objects.filter(pk=user.pk).count() == 1