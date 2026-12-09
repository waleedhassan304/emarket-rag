"""Unit tests for ABAC permission serializer validation."""
import uuid

import pytest

from apps.rbac.serializers import PermissionCopySerializer, PermissionGrantSerializer


@pytest.mark.django_db
class TestPermissionGrantSerializerValidation:
    """Tests for PermissionGrantSerializer codename validation (Requirement 2.4)."""

    def test_invalid_codename_format_missing_dot(self):
        """Codename without 'app_label.codename' format returns validation error."""
        data = {"user_id": str(uuid.uuid4()), "codename": "no_dot_codename"}
        serializer = PermissionGrantSerializer(data=data)

        assert not serializer.is_valid()
        assert "codename" in serializer.errors
        assert "Invalid codename format" in serializer.errors["codename"][0]

    def test_nonexistent_permission_codename(self):
        """A well-formatted but non-existent codename returns validation error."""
        data = {
            "user_id": str(uuid.uuid4()),
            "codename": "fake_app.nonexistent_permission",
        }
        serializer = PermissionGrantSerializer(data=data)

        assert not serializer.is_valid()
        assert "codename" in serializer.errors
        assert "does not exist" in serializer.errors["codename"][0]


@pytest.mark.django_db
class TestPermissionCopySerializerValidation:
    """Tests for PermissionCopySerializer source_user_id validation (Requirement 5.4)."""

    def test_nonexistent_source_user(self):
        """A non-existent source_user_id returns validation error."""
        data = {
            "source_user_id": str(uuid.uuid4()),
            "target_user_id": str(uuid.uuid4()),
        }
        serializer = PermissionCopySerializer(data=data)

        assert not serializer.is_valid()
        assert "source_user_id" in serializer.errors
        assert "does not exist" in serializer.errors["source_user_id"][0]
