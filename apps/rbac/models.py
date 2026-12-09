"""RBAC models — UserOrganizationRole, UserPermissionOverride, CustomRole, CustomRoleAssignment."""
from django.conf import settings
from django.db import models

from apps.core.models import BaseModel


class UserOrganizationRole(BaseModel):
    """Scopes a user's role assignment to a specific brand account."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_roles",
    )
    group = models.ForeignKey(
        "auth.Group",
        on_delete=models.CASCADE,
        related_name="organization_assignments",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="roles_assigned",
    )

    class Meta:
        db_table = "rbac_user_organization_role"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "group", "brand_account"],
                name="unique_user_group_brand",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.group.name} @ {self.brand_account}"


class UserPermissionOverride(BaseModel):
    """Individual per-user permission grant/revoke, scoped to a brand_account."""

    ACTION_GRANT = "grant"
    ACTION_REVOKE = "revoke"
    ACTION_CHOICES = [(ACTION_GRANT, "Grant"), (ACTION_REVOKE, "Revoke")]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="permission_overrides",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="permission_overrides",
    )
    permission = models.ForeignKey(
        "auth.Permission",
        on_delete=models.CASCADE,
        related_name="user_overrides",
    )
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="overrides_created",
    )

    class Meta:
        db_table = "rbac_user_permission_override"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "brand_account", "permission"],
                name="unique_user_brand_permission_override",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.permission.codename} ({self.action}) @ {self.brand_account}"


class CustomRole(BaseModel):
    """Admin-defined role template that bundles permission groups and individual permissions."""

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="custom_roles",
    )
    attached_groups = models.ManyToManyField(
        "auth.Group",
        blank=True,
        related_name="custom_roles",
    )
    attached_permissions = models.ManyToManyField(
        "auth.Permission",
        blank=True,
        related_name="custom_roles",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_roles_created",
    )

    class Meta:
        db_table = "rbac_custom_role"
        constraints = [
            models.UniqueConstraint(
                fields=["name", "brand_account"],
                condition=models.Q(deleted_at__isnull=True),
                name="unique_custom_role_name_per_brand",
            )
        ]

    def __str__(self):
        return f"{self.name} @ {self.brand_account}"


class CustomRoleAssignment(BaseModel):
    """Associates a user with a custom role within a brand_account."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="custom_role_assignments",
    )
    custom_role = models.ForeignKey(
        "rbac.CustomRole",
        on_delete=models.CASCADE,
        related_name="assignments",
    )
    brand_account = models.ForeignKey(
        "identity.BrandAccount",
        on_delete=models.CASCADE,
        related_name="custom_role_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="custom_role_assignments_made",
    )

    class Meta:
        db_table = "rbac_custom_role_assignment"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "custom_role", "brand_account"],
                condition=models.Q(deleted_at__isnull=True),
                name="unique_user_custom_role_brand",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.custom_role.name} @ {self.brand_account}"
