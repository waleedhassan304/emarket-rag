"""RBAC Django Admin configuration."""
from django.contrib import admin

from apps.rbac.models import CustomRole, CustomRoleAssignment, UserOrganizationRole, UserPermissionOverride


class UserOrganizationRoleInline(admin.TabularInline):
    """Inline for UserOrganizationRole on User admin page."""

    model = UserOrganizationRole
    extra = 0
    fk_name = "user"
    readonly_fields = ("assigned_at",)


@admin.register(UserOrganizationRole)
class UserOrganizationRoleAdmin(admin.ModelAdmin):
    """Admin for UserOrganizationRole."""

    list_display = ("user", "group", "brand_account", "is_active", "assigned_at")
    list_filter = ("group", "brand_account", "is_active")
    search_fields = ("user__username", "user__email")
    readonly_fields = ("assigned_at",)
    actions = ["activate_roles", "deactivate_roles"]

    @admin.action(description="Activate selected roles")
    def activate_roles(self, request, queryset):
        queryset.update(is_active=True)

    @admin.action(description="Deactivate selected roles")
    def deactivate_roles(self, request, queryset):
        queryset.update(is_active=False)


@admin.register(UserPermissionOverride)
class UserPermissionOverrideAdmin(admin.ModelAdmin):
    """Admin for UserPermissionOverride."""

    list_display = ("user", "brand_account", "permission", "action", "granted_by")
    list_filter = ("brand_account", "action")
    search_fields = ("user__username", "user__email")


class CustomRoleAssignmentInline(admin.TabularInline):
    """Inline for CustomRoleAssignment on CustomRole admin page."""

    model = CustomRoleAssignment
    extra = 0
    fk_name = "custom_role"
    readonly_fields = ("assigned_by",)


@admin.register(CustomRole)
class CustomRoleAdmin(admin.ModelAdmin):
    """Admin for CustomRole — create/manage custom roles with group and permission attachments."""

    list_display = ("name", "brand_account", "created_by", "created_at")
    list_filter = ("brand_account",)
    search_fields = ("name", "description")
    filter_horizontal = ("attached_groups", "attached_permissions")
    inlines = [CustomRoleAssignmentInline]


@admin.register(CustomRoleAssignment)
class CustomRoleAssignmentAdmin(admin.ModelAdmin):
    """Admin for CustomRoleAssignment — assign custom roles to users."""

    list_display = ("user", "custom_role", "brand_account", "assigned_by", "created_at")
    list_filter = ("brand_account", "custom_role")
    search_fields = ("user__username", "user__email", "custom_role__name")
