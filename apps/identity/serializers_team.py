"""Serializers for Brand Owner Team Management endpoints."""
from django.contrib.auth.models import Permission
from rest_framework import serializers

from apps.rbac.constants import ROLE_HIERARCHY


# Roles a Brand Owner is allowed to create/assign
ALLOWED_TEAM_ROLES = ("brand_admin", "brand_staff")

# Groups that cannot be assigned from Brand Portal
BLOCKED_GROUPS = ("platform_admin", "brand_owner")


class BrandTeamCreateSerializer(serializers.Serializer):
    """Serializer for creating a brand team member."""

    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    role_name = serializers.ChoiceField(choices=ALLOWED_TEAM_ROLES)


class BrandTeamUpdateSerializer(serializers.Serializer):
    """Serializer for updating a brand team member."""

    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    email = serializers.EmailField(required=False)


class BrandTeamUserSerializer(serializers.Serializer):
    """Read-only output serializer for team user list/detail."""

    id = serializers.UUIDField(read_only=True)
    username = serializers.CharField(read_only=True)
    email = serializers.EmailField(read_only=True)
    first_name = serializers.CharField(read_only=True)
    last_name = serializers.CharField(read_only=True)
    phone = serializers.CharField(read_only=True)
    is_active = serializers.BooleanField(read_only=True)
    groups = serializers.ListField(child=serializers.CharField(), read_only=True)
    last_login = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)


class BrandTeamGroupActionSerializer(serializers.Serializer):
    """Serializer for assigning/removing a group."""

    group_name = serializers.CharField()

    def validate_group_name(self, value):
        if value in BLOCKED_GROUPS:
            raise serializers.ValidationError(
                f"Cannot assign/remove the '{value}' group from Brand Portal."
            )
        if value not in ROLE_HIERARCHY:
            raise serializers.ValidationError(
                f"Group '{value}' does not exist."
            )
        return value


class BrandTeamPermissionActionSerializer(serializers.Serializer):
    """Serializer for granting/revoking an individual permission."""

    codename = serializers.CharField()

    def validate_codename(self, value):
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
