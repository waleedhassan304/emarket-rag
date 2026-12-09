"""DRF permission classes for RBAC enforcement."""
from rest_framework.permissions import BasePermission

from apps.rbac.constants import ROLE_HIERARCHY
from apps.rbac.models import UserOrganizationRole
from apps.rbac.services import RBACService


class HasDjangoPermission(BasePermission):
    """Check request.user.has_perm(codename)."""

    def __init__(self, codename):
        self.codename = codename

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        return request.user.has_perm(self.codename)

    @property
    def message(self):
        return f"Permission '{self.codename}' required."


class HasOrgPermission(BasePermission):
    """Check RBACService.has_org_permission using request.brand_account."""

    def __init__(self, codename):
        self.codename = codename

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        brand_account = getattr(request, "brand_account", None)
        return RBACService.has_org_permission(request.user, self.codename, brand_account)

    @property
    def message(self):
        return f"Organization permission '{self.codename}' required."


class IsInGroup(BasePermission):
    """Check whether user belongs to a specified Django Group."""

    def __init__(self, group_name):
        self.group_name = group_name

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        user_roles = getattr(request, "user_roles", set())
        return self.group_name in user_roles

    @property
    def message(self):
        return f"Membership in group '{self.group_name}' required."


class HasMinimumRole(BasePermission):
    """Check whether user's highest role hierarchy level >= min_level."""

    def __init__(self, min_level):
        self.min_level = min_level

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        user_roles = getattr(request, "user_roles", set())
        if not user_roles:
            return False
        max_level = max(
            (ROLE_HIERARCHY.get(r, 0) for r in user_roles), default=0
        )
        return max_level >= self.min_level

    @property
    def message(self):
        return f"Minimum role level {self.min_level} required."


class IsOwnerOrAdmin(BasePermission):
    """Object-level: obj.user == request.user OR user is brand_admin+."""

    message = "You must be the owner or an admin to access this resource."

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if getattr(obj, "user", None) == request.user:
            return True
        user_roles = getattr(request, "user_roles", set())
        if not user_roles:
            return False
        max_level = max(
            (ROLE_HIERARCHY.get(r, 0) for r in user_roles), default=0
        )
        return max_level >= ROLE_HIERARCHY["brand_admin"]


class IsBrandMember(BasePermission):
    """Check whether an active UserOrganizationRole exists for user + brand_account."""

    message = "You must be a member of this brand to access this resource."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return False
        return UserOrganizationRole.objects.filter(
            user=request.user,
            brand_account=brand_account,
            is_active=True,
        ).exists()
