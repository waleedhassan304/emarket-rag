"""RBAC serializers."""
from django.contrib.auth.models import Permission

from rest_framework import serializers

from apps.identity.models import User


class RoleSerializer(serializers.Serializer):
    """Serializer for role list endpoint."""

    name = serializers.CharField()
    hierarchy_level = serializers.IntegerField()
    permissions = serializers.ListField(child=serializers.CharField())


class RoleAssignSerializer(serializers.Serializer):
    """Serializer for role assignment."""

    user_id = serializers.UUIDField()
    role_name = serializers.CharField()
    brand_account_id = serializers.UUIDField(required=False, allow_null=True)


class RoleRevokeSerializer(serializers.Serializer):
    """Serializer for role revocation."""

    user_id = serializers.UUIDField()
    role_name = serializers.CharField()
    brand_account_id = serializers.UUIDField(required=False, allow_null=True)


class UserRoleDetailSerializer(serializers.Serializer):
    """Serializer for current user's role details."""

    roles = RoleSerializer(many=True)
    permissions = serializers.ListField(child=serializers.CharField())
    org_assignments = serializers.ListField()


class PermissionGrantSerializer(serializers.Serializer):
    """Serializer for granting an individual permission to a user."""

    user_id = serializers.UUIDField()
    codename = serializers.CharField()

    def validate_codename(self, value):
        """Validate codename exists in Permission table via app_label.codename split."""
        if "." not in value:
            raise serializers.ValidationError(
                f"Invalid codename format '{value}'. Expected 'app_label.codename'."
            )
        app_label, perm_codename = value.split(".", 1)
        if not Permission.objects.filter(
            content_type__app_label=app_label, codename=perm_codename
        ).exists():
            raise serializers.ValidationError(
                f"Permission '{value}' does not exist."
            )
        return value


class PermissionRevokeSerializer(serializers.Serializer):
    """Serializer for revoking an individual permission from a user."""

    user_id = serializers.UUIDField()
    codename = serializers.CharField()

    def validate_codename(self, value):
        """Validate codename exists in Permission table via app_label.codename split."""
        if "." not in value:
            raise serializers.ValidationError(
                f"Invalid codename format '{value}'. Expected 'app_label.codename'."
            )
        app_label, perm_codename = value.split(".", 1)
        if not Permission.objects.filter(
            content_type__app_label=app_label, codename=perm_codename
        ).exists():
            raise serializers.ValidationError(
                f"Permission '{value}' does not exist."
            )
        return value


class PermissionCopySerializer(serializers.Serializer):
    """Serializer for copying permissions from one user to another."""

    source_user_id = serializers.UUIDField()
    target_user_id = serializers.UUIDField()
    codenames = serializers.ListField(
        child=serializers.CharField(), required=False, allow_null=True
    )

    def validate_source_user_id(self, value):
        """Validate source user exists."""
        if not User.objects.filter(id=value).exists():
            raise serializers.ValidationError(
                "Source user does not exist."
            )
        return value

    def validate_codenames(self, value):
        """Validate each codename if provided."""
        if value is None:
            return value
        for codename in value:
            if "." not in codename:
                raise serializers.ValidationError(
                    f"Invalid codename format '{codename}'. Expected 'app_label.codename'."
                )
            app_label, perm_codename = codename.split(".", 1)
            if not Permission.objects.filter(
                content_type__app_label=app_label, codename=perm_codename
            ).exists():
                raise serializers.ValidationError(
                    f"Permission '{codename}' does not exist."
                )
        return value


class EffectivePermissionSerializer(serializers.Serializer):
    """Output serializer for listing a user's effective permissions (read-only)."""

    user_id = serializers.UUIDField(read_only=True)
    brand_account_id = serializers.UUIDField(read_only=True)
    groups = serializers.ListField(child=serializers.CharField(), read_only=True)
    permissions = serializers.ListField(read_only=True)
    revoked = serializers.ListField(read_only=True)


class PermissionRegistrySerializer(serializers.Serializer):
    """Output serializer for listing available permissions (read-only)."""

    app_label = serializers.CharField(read_only=True)
    codename = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)


class CustomRoleCreateSerializer(serializers.Serializer):
    """Serializer for creating a custom role."""

    name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, default="", allow_blank=True)
    group_names = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    permission_codenames = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class CustomRoleUpdateSerializer(serializers.Serializer):
    """Serializer for updating a custom role."""

    name = serializers.CharField(max_length=100, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    group_names = serializers.ListField(child=serializers.CharField(), required=False)
    permission_codenames = serializers.ListField(child=serializers.CharField(), required=False)


class CustomRoleAssignSerializer(serializers.Serializer):
    """Serializer for assigning/unassigning a custom role."""

    user_id = serializers.UUIDField()


class CustomRoleDetailSerializer(serializers.Serializer):
    """Output serializer for custom role detail."""

    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    brand_account_id = serializers.UUIDField(read_only=True)
    attached_groups = serializers.ListField(child=serializers.CharField(), read_only=True)
    attached_permissions = serializers.ListField(child=serializers.CharField(), read_only=True)
    effective_permissions = serializers.ListField(child=serializers.CharField(), read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
