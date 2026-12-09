"""RBAC URL configuration."""
from django.urls import path

from apps.rbac.views import (
    CurrentUserRolesView,
    CustomRoleAssignView,
    CustomRoleCreateView,
    CustomRoleDeleteView,
    CustomRoleDetailView,
    CustomRoleListView,
    CustomRoleUnassignView,
    CustomRoleUpdateView,
    CustomRoleUsersView,
    PermissionCopyView,
    PermissionGrantView,
    PermissionRegistryView,
    PermissionRevokeView,
    RoleAssignView,
    RoleListView,
    RoleRevokeView,
    UserCustomRolesView,
    UserEffectivePermissionsView,
)

app_name = "rbac"

urlpatterns = [
    path("roles/", RoleListView.as_view(), name="role-list"),
    path("assign/", RoleAssignView.as_view(), name="role-assign"),
    path("revoke/", RoleRevokeView.as_view(), name="role-revoke"),
    path("me/", CurrentUserRolesView.as_view(), name="current-user-roles"),
    path("permissions/grant/", PermissionGrantView.as_view(), name="permission-grant"),
    path("permissions/revoke/", PermissionRevokeView.as_view(), name="permission-revoke"),
    path("permissions/copy/", PermissionCopyView.as_view(), name="permission-copy"),
    path("permissions/users/<uuid:user_id>/", UserEffectivePermissionsView.as_view(), name="user-effective-permissions"),
    path("permissions/registry/", PermissionRegistryView.as_view(), name="permission-registry"),
    # Custom roles
    path("custom-roles/", CustomRoleListView.as_view(), name="custom-role-list"),
    path("custom-roles/create/", CustomRoleCreateView.as_view(), name="custom-role-create"),
    path("custom-roles/<uuid:role_id>/", CustomRoleDetailView.as_view(), name="custom-role-detail"),
    path("custom-roles/<uuid:role_id>/update/", CustomRoleUpdateView.as_view(), name="custom-role-update"),
    path("custom-roles/<uuid:role_id>/delete/", CustomRoleDeleteView.as_view(), name="custom-role-delete"),
    path("custom-roles/<uuid:role_id>/assign/", CustomRoleAssignView.as_view(), name="custom-role-assign"),
    path("custom-roles/<uuid:role_id>/unassign/", CustomRoleUnassignView.as_view(), name="custom-role-unassign"),
    path("custom-roles/<uuid:role_id>/users/", CustomRoleUsersView.as_view(), name="custom-role-users"),
    path("custom-roles/user/<uuid:user_id>/", UserCustomRolesView.as_view(), name="user-custom-roles"),
]
