from django.urls import path

from apps.identity.views import (
    OutletConfigureAPIView,
    OutletListAPIView,
    SwitchOutletAPIView,
)
from apps.identity.views_team import (
    BrandTeamActivateView,
    BrandTeamCreateView,
    BrandTeamDeactivateView,
    BrandTeamDetailView,
    BrandTeamGroupAssignView,
    BrandTeamGroupListView,
    BrandTeamGroupRemoveView,
    BrandTeamListView,
    BrandTeamPermissionGrantView,
    BrandTeamPermissionListView,
    BrandTeamPermissionRevokeView,
    BrandTeamUpdateView,
    BrandTeamUserPermissionsView,
)

urlpatterns = [
    # Brand outlet management
    path("brand/outlets/configure/", OutletConfigureAPIView.as_view(), name="brand-outlets-configure"),
    path("brand/outlets/", OutletListAPIView.as_view(), name="brand-outlets-list"),
    path("brand/switch-outlet/", SwitchOutletAPIView.as_view(), name="brand-switch-outlet"),

    # Brand team management
    path("brand/team/users/", BrandTeamListView.as_view(), name="brand-team-list"),
    path("brand/team/users/create/", BrandTeamCreateView.as_view(), name="brand-team-create"),
    path("brand/team/users/<uuid:user_id>/", BrandTeamDetailView.as_view(), name="brand-team-detail"),
    path("brand/team/users/<uuid:user_id>/update/", BrandTeamUpdateView.as_view(), name="brand-team-update"),
    path("brand/team/users/<uuid:user_id>/deactivate/", BrandTeamDeactivateView.as_view(), name="brand-team-deactivate"),
    path("brand/team/users/<uuid:user_id>/activate/", BrandTeamActivateView.as_view(), name="brand-team-activate"),

    # Brand team — groups
    path("brand/team/groups/", BrandTeamGroupListView.as_view(), name="brand-team-group-list"),
    path("brand/team/users/<uuid:user_id>/groups/assign/", BrandTeamGroupAssignView.as_view(), name="brand-team-group-assign"),
    path("brand/team/users/<uuid:user_id>/groups/remove/", BrandTeamGroupRemoveView.as_view(), name="brand-team-group-remove"),

    # Brand team — permissions
    path("brand/team/permissions/", BrandTeamPermissionListView.as_view(), name="brand-team-permission-list"),
    path("brand/team/users/<uuid:user_id>/permissions/", BrandTeamUserPermissionsView.as_view(), name="brand-team-user-permissions"),
    path("brand/team/users/<uuid:user_id>/permissions/grant/", BrandTeamPermissionGrantView.as_view(), name="brand-team-permission-grant"),
    path("brand/team/users/<uuid:user_id>/permissions/revoke/", BrandTeamPermissionRevokeView.as_view(), name="brand-team-permission-revoke"),
]
