"""Brand Owner Team Management views."""
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.models import BrandAccount, User
from apps.identity.serializers_team import (
    ALLOWED_TEAM_ROLES,
    BLOCKED_GROUPS,
    BrandTeamCreateSerializer,
    BrandTeamGroupActionSerializer,
    BrandTeamPermissionActionSerializer,
    BrandTeamUpdateSerializer,
    BrandTeamUserSerializer,
)
from apps.rbac.constants import ROLE_HIERARCHY
from apps.rbac.models import UserOrganizationRole
from apps.rbac.permissions import HasMinimumRole
from apps.rbac.services import PermissionEngine, RBACService


# =============================================================================
# Base View
# =============================================================================


class BrandTeamBaseView(APIView):
    """Base view with brand owner auth and common helpers."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_owner"])]

    def get_brand_account(self, request):
        """Resolve brand_account from request (set by RBACMiddleware)."""
        brand_account = getattr(request, "brand_account", None)
        if not brand_account:
            raise PermissionDenied("Brand account not resolved. Provide X-Brand-Account-ID header.")
        return brand_account

    def get_team_queryset(self, brand_account):
        """Get users with active org roles in this brand, excluding platform_admin."""
        user_ids = (
            UserOrganizationRole.objects.filter(
                brand_account=brand_account, is_active=True
            )
            .exclude(group__name="platform_admin")
            .values_list("user_id", flat=True)
            .distinct()
        )
        return User.objects.filter(id__in=user_ids)

    def get_target_user(self, user_id, brand_account):
        """Fetch target user and verify they belong to this brand."""
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return None

        if not UserOrganizationRole.objects.filter(
            user=user, brand_account=brand_account, is_active=True
        ).exists():
            return None
        return user

    def validate_target(self, request, target_user):
        """Common guard: no self-edit, no platform_admin, no brand_owner."""
        if target_user == request.user:
            raise PermissionDenied("Cannot modify your own account from this endpoint.")

        if target_user.groups.filter(name="platform_admin").exists():
            raise PermissionDenied("Cannot modify platform admin users.")

        if target_user.groups.filter(name="brand_owner").exists():
            raise PermissionDenied("Cannot modify another brand owner.")

    def serialize_user(self, user, brand_account):
        """Serialize a user with their groups in this brand."""
        roles = RBACService.get_user_roles(user, brand_account)
        return {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "phone": getattr(user, "phone", "") or "",
            "is_active": user.is_active,
            "groups": list(roles),
            "last_login": user.last_login,
            "created_at": user.created_at if hasattr(user, "created_at") else user.date_joined,
        }


# =============================================================================
# User CRUD Views
# =============================================================================


class BrandTeamListView(BrandTeamBaseView):
    """GET /api/v1/identity/brand/team/users/ — list all users in the brand."""

    def get(self, request):
        brand_account = self.get_brand_account(request)
        users = self.get_team_queryset(brand_account)
        data = [self.serialize_user(u, brand_account) for u in users]
        return Response({"status": "success", "data": data})


class BrandTeamCreateView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/ — create a brand_admin or brand_staff."""

    def post(self, request):
        brand_account = self.get_brand_account(request)
        serializer = BrandTeamCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        first_name = serializer.validated_data["first_name"]
        last_name = serializer.validated_data["last_name"]
        phone = serializer.validated_data.get("phone", "")
        role_name = serializer.validated_data["role_name"]

        # Check duplicate email
        if User.objects.filter(email=email).exists():
            return Response(
                {"detail": "A user with this email already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Create user
        username = email.split("@")[0]
        user = User(
            username=username,
            email=email,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            role=User.ROLE_BRAND,
            requires_password_reset=True,
        )
        user.set_unusable_password()
        user.save()

        # Assign role via RBACService (creates UserOrganizationRole)
        try:
            RBACService.assign_role(
                user=user,
                group_name=role_name,
                brand_account=brand_account,
                assigned_by=request.user,
            )
        except ValidationError as e:
            user.delete()
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        data = self.serialize_user(user, brand_account)
        return Response(
            {"status": "success", "data": data},
            status=status.HTTP_201_CREATED,
        )


class BrandTeamDetailView(BrandTeamBaseView):
    """GET /api/v1/identity/brand/team/users/<uuid>/ — get user detail."""

    def get(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        data = self.serialize_user(target_user, brand_account)

        # Include effective permissions
        effective = PermissionEngine.get_effective_permissions_detailed(
            target_user, brand_account
        )
        data["permissions"] = [
            entry for entry in effective if entry["source"] in ("group", "grant", "custom_role")
        ]
        data["revoked_permissions"] = [
            entry for entry in effective if entry["source"] == "revoked"
        ]

        return Response({"status": "success", "data": data})


class BrandTeamUpdateView(BrandTeamBaseView):
    """PATCH /api/v1/identity/brand/team/users/<uuid>/ — edit user fields."""

    def patch(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        serializer = BrandTeamUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Check email uniqueness if changing
        new_email = serializer.validated_data.get("email")
        if new_email and new_email != target_user.email:
            if User.objects.filter(email=new_email).exclude(id=target_user.id).exists():
                return Response(
                    {"detail": "A user with this email already exists."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Apply updates
        for field, value in serializer.validated_data.items():
            setattr(target_user, field, value)
        target_user.save()

        data = self.serialize_user(target_user, brand_account)
        return Response({"status": "success", "data": data})


class BrandTeamDeactivateView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/deactivate/ — deactivate user."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        target_user.is_active = False
        target_user.save(update_fields=["is_active"])

        return Response({"detail": "User deactivated."})


class BrandTeamActivateView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/activate/ — activate user."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        target_user.is_active = True
        target_user.save(update_fields=["is_active"])

        return Response({"detail": "User activated."})


# =============================================================================
# Group Management Views
# =============================================================================


class BrandTeamGroupListView(BrandTeamBaseView):
    """GET /api/v1/identity/brand/team/groups/ — list available groups (excludes platform_admin)."""

    def get(self, request):
        self.get_brand_account(request)  # auth check
        groups = Group.objects.exclude(name__in=BLOCKED_GROUPS).values_list("name", flat=True)
        return Response({"status": "success", "data": list(groups)})


class BrandTeamGroupAssignView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/groups/assign/ — assign group."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        serializer = BrandTeamGroupActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        group_name = serializer.validated_data["group_name"]

        try:
            RBACService.assign_role(
                user=target_user,
                group_name=group_name,
                brand_account=brand_account,
                assigned_by=request.user,
            )
        except ValidationError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"detail": f"Group '{group_name}' assigned to user."})


class BrandTeamGroupRemoveView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/groups/remove/ — remove group."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        serializer = BrandTeamGroupActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        group_name = serializer.validated_data["group_name"]

        try:
            RBACService.revoke_role(
                user=target_user,
                group_name=group_name,
                brand_account=brand_account,
            )
        except ValidationError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"detail": f"Group '{group_name}' removed from user."})


# =============================================================================
# Permission Management Views
# =============================================================================


class BrandTeamPermissionListView(BrandTeamBaseView):
    """GET /api/v1/identity/brand/team/permissions/ — list all available permissions."""

    def get(self, request):
        self.get_brand_account(request)  # auth check
        permissions = Permission.objects.all().select_related("content_type")
        data = [
            {
                "app_label": perm.content_type.app_label,
                "codename": perm.codename,
                "name": perm.name,
                "full_codename": f"{perm.content_type.app_label}.{perm.codename}",
            }
            for perm in permissions
        ]
        return Response({"status": "success", "data": data})


class BrandTeamPermissionGrantView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/permissions/grant/ — grant permission."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        serializer = BrandTeamPermissionActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        codename = serializer.validated_data["codename"]

        try:
            PermissionEngine.grant_permission(
                admin_user=request.user,
                target_user=target_user,
                codename=codename,
                brand_account=brand_account,
            )
        except PermissionDenied as e:
            return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)

        return Response({"detail": f"Permission '{codename}' granted to user."})


class BrandTeamPermissionRevokeView(BrandTeamBaseView):
    """POST /api/v1/identity/brand/team/users/<uuid>/permissions/revoke/ — revoke permission."""

    def post(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        self.validate_target(request, target_user)

        serializer = BrandTeamPermissionActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        codename = serializer.validated_data["codename"]

        try:
            PermissionEngine.revoke_permission(
                admin_user=request.user,
                target_user=target_user,
                codename=codename,
                brand_account=brand_account,
            )
        except PermissionDenied as e:
            return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)

        return Response({"detail": f"Permission '{codename}' revoked from user."})


class BrandTeamUserPermissionsView(BrandTeamBaseView):
    """GET /api/v1/identity/brand/team/users/<uuid>/permissions/ — effective permissions."""

    def get(self, request, user_id):
        brand_account = self.get_brand_account(request)
        target_user = self.get_target_user(user_id, brand_account)
        if not target_user:
            return Response(
                {"detail": "User not found in your brand."},
                status=status.HTTP_404_NOT_FOUND,
            )

        detailed = PermissionEngine.get_effective_permissions_detailed(
            target_user, brand_account
        )
        groups = list(RBACService.get_user_roles(target_user, brand_account))

        permissions = [
            entry for entry in detailed if entry["source"] in ("group", "grant", "custom_role")
        ]
        revoked = [entry for entry in detailed if entry["source"] == "revoked"]

        return Response({
            "status": "success",
            "data": {
                "user_id": str(target_user.id),
                "brand_account_id": str(brand_account.id),
                "groups": groups,
                "permissions": permissions,
                "revoked": revoked,
            },
        })
