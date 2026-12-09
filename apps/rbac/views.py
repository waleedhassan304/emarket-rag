"""RBAC API views."""
from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.models import BrandAccount, User
from apps.rbac.constants import PERMISSION_MATRIX, ROLE_HIERARCHY
from apps.rbac.permissions import HasMinimumRole
from django.contrib.auth.models import Permission
from apps.rbac.serializers import (
    PermissionCopySerializer,
    PermissionGrantSerializer,
    PermissionRegistrySerializer,
    PermissionRevokeSerializer,
    RoleAssignSerializer,
    RoleRevokeSerializer,
)
from apps.rbac.services import PermissionEngine, RBACService


class RoleListView(APIView):
    """GET /api/v1/rbac/roles/ — list all roles with permissions (platform_admin only)."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(100)]

    def get(self, request):
        roles = []
        for role_name, level in ROLE_HIERARCHY.items():
            roles.append({
                "name": role_name,
                "hierarchy_level": level,
                "permissions": PERMISSION_MATRIX.get(role_name, []),
            })
        return Response(roles)


class RoleAssignView(APIView):
    """POST /api/v1/rbac/assign/ — assign a role to a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(40)]

    def post(self, request):
        serializer = RoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = serializer.validated_data["user_id"]
        role_name = serializer.validated_data["role_name"]
        brand_account_id = serializer.validated_data.get("brand_account_id")

        # Validate user exists
        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST
            )

        # Validate role name
        if role_name not in ROLE_HIERARCHY:
            return Response(
                {"detail": f"Role '{role_name}' does not exist."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Role escalation prevention
        assigner_roles = getattr(request, "user_roles", set())
        assigner_max_level = max(
            (ROLE_HIERARCHY.get(r, 0) for r in assigner_roles), default=0
        )
        target_level = ROLE_HIERARCHY[role_name]
        if target_level > assigner_max_level:
            return Response(
                {"detail": "Cannot assign a role higher than your own."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Resolve brand_account
        brand_account = None
        if brand_account_id:
            try:
                brand_account = BrandAccount.objects.get(id=brand_account_id)
            except BrandAccount.DoesNotExist:
                return Response(
                    {"detail": "Brand account not found."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            RBACService.assign_role(
                user=target_user,
                group_name=role_name,
                brand_account=brand_account,
                assigned_by=request.user,
            )
        except ValidationError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {"detail": f"Role '{role_name}' assigned to user."},
            status=status.HTTP_201_CREATED,
        )


class RoleRevokeView(APIView):
    """POST /api/v1/rbac/revoke/ — revoke a role from a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(40)]

    def post(self, request):
        serializer = RoleRevokeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = serializer.validated_data["user_id"]
        role_name = serializer.validated_data["role_name"]
        brand_account_id = serializer.validated_data.get("brand_account_id")

        # Validate user exists
        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST
            )

        # Resolve brand_account
        brand_account = None
        if brand_account_id:
            try:
                brand_account = BrandAccount.objects.get(id=brand_account_id)
            except BrandAccount.DoesNotExist:
                return Response(
                    {"detail": "Brand account not found."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            RBACService.revoke_role(
                user=target_user,
                group_name=role_name,
                brand_account=brand_account,
            )
        except ValidationError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {"detail": f"Role '{role_name}' revoked from user."},
            status=status.HTTP_200_OK,
        )


class CurrentUserRolesView(APIView):
    """GET /api/v1/rbac/me/ — return current user's roles and permissions."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        user_roles = set(user.groups.values_list("name", flat=True))

        roles = []
        all_permissions = set()
        for role_name in user_roles:
            level = ROLE_HIERARCHY.get(role_name, 0)
            perms = PERMISSION_MATRIX.get(role_name, [])
            roles.append({
                "name": role_name,
                "hierarchy_level": level,
                "permissions": perms,
            })
            all_permissions.update(perms)

        # Org assignments
        from apps.rbac.models import UserOrganizationRole
        org_assignments = list(
            UserOrganizationRole.objects.filter(user=user, is_active=True).values(
                "group__name", "brand_account__name", "brand_account__id"
            )
        )

        return Response({
            "roles": roles,
            "permissions": sorted(all_permissions),
            "org_assignments": org_assignments,
        })


class PermissionGrantView(APIView):
    """POST /api/v1/rbac/permissions/grant/ — grant an individual permission to a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PermissionGrantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = serializer.validated_data["user_id"]
        codename = serializer.validated_data["codename"]

        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            PermissionEngine.grant_permission(
                admin_user=request.user,
                target_user=target_user,
                codename=codename,
                brand_account=brand_account,
            )
        except PermissionDenied as e:
            return Response(
                {"detail": str(e)}, status=status.HTTP_403_FORBIDDEN
            )

        return Response(
            {"detail": f"Permission '{codename}' granted to user."},
            status=status.HTTP_201_CREATED,
        )


class PermissionRevokeView(APIView):
    """POST /api/v1/rbac/permissions/revoke/ — revoke an individual permission from a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PermissionRevokeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_id = serializer.validated_data["user_id"]
        codename = serializer.validated_data["codename"]

        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST
            )

        PermissionEngine.revoke_permission(
            admin_user=request.user,
            target_user=target_user,
            codename=codename,
            brand_account=brand_account,
        )

        return Response(
            {"detail": f"Permission '{codename}' revoked from user."},
            status=status.HTTP_200_OK,
        )


class PermissionCopyView(APIView):
    """POST /api/v1/rbac/permissions/copy/ — copy permissions from one user to another."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = PermissionCopySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        source_user_id = serializer.validated_data["source_user_id"]
        target_user_id = serializer.validated_data["target_user_id"]
        codenames = serializer.validated_data.get("codenames")

        source_user = User.objects.get(id=source_user_id)
        target_user = User.objects.get(id=target_user_id)

        try:
            PermissionEngine.copy_permissions(
                admin_user=request.user,
                source_user=source_user,
                target_user=target_user,
                brand_account=brand_account,
                codenames=codenames,
            )
        except PermissionDenied as e:
            return Response(
                {"detail": str(e)}, status=status.HTTP_403_FORBIDDEN
            )

        return Response(
            {"detail": "Permissions copied successfully."},
            status=status.HTTP_201_CREATED,
        )


class UserEffectivePermissionsView(APIView):
    """GET /api/v1/rbac/permissions/users/<uuid:user_id>/ — effective permissions for a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request, user_id):
        brand_account = getattr(request, "brand_account", None)
        if brand_account is None:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response(
                {"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST
            )

        detailed = PermissionEngine.get_effective_permissions_detailed(
            target_user, brand_account
        )
        groups = list(RBACService.get_user_roles(target_user, brand_account))

        permissions = [
            entry for entry in detailed if entry["source"] in ("group", "grant")
        ]
        revoked = [
            entry for entry in detailed if entry["source"] == "revoked"
        ]

        return Response({
            "user_id": str(target_user.id),
            "brand_account_id": str(brand_account.id),
            "groups": groups,
            "permissions": permissions,
            "revoked": revoked,
        })


class PermissionRegistryView(APIView):
    """GET /api/v1/rbac/permissions/registry/ — list all available permissions."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request):
        permissions = Permission.objects.all().select_related("content_type")
        data = [
            {
                "app_label": perm.content_type.app_label,
                "codename": perm.codename,
                "name": perm.name,
            }
            for perm in permissions
        ]
        return Response(data)


class CustomRoleListView(APIView):
    """GET /api/v1/rbac/custom-roles/ — list all custom roles for the brand."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request):
        brand_account = self._resolve_brand(request)
        if isinstance(brand_account, Response):
            return brand_account

        from apps.rbac.services import CustomRoleService
        roles = CustomRoleService.list_roles(brand_account)
        data = []
        for role in roles:
            data.append({
                "id": str(role.id),
                "name": role.name,
                "description": role.description,
                "brand_account_id": str(role.brand_account_id),
                "attached_groups": list(role.attached_groups.values_list("name", flat=True)),
                "attached_permissions": [
                    f"{p.content_type.app_label}.{p.codename}"
                    for p in role.attached_permissions.select_related("content_type").all()
                ],
                "effective_permissions": list(CustomRoleService.get_role_effective_permissions(role)),
                "created_at": role.created_at,
                "updated_at": role.updated_at,
            })
        return Response(data)

    def _resolve_brand(self, request):
        brand_id = request.headers.get("X-Brand-Account-ID")
        if not brand_id:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return BrandAccount.objects.get(id=brand_id)
        except BrandAccount.DoesNotExist:
            return Response(
                {"detail": "Brand account not found."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class CustomRoleCreateView(APIView):
    """POST /api/v1/rbac/custom-roles/ — create a custom role."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request):
        brand_account = self._resolve_brand(request)
        if isinstance(brand_account, Response):
            return brand_account

        from apps.rbac.serializers import CustomRoleCreateSerializer
        from apps.rbac.services import CustomRoleService

        serializer = CustomRoleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            role = CustomRoleService.create_role(
                admin_user=request.user,
                brand_account=brand_account,
                name=serializer.validated_data["name"],
                description=serializer.validated_data.get("description", ""),
                groups=serializer.validated_data.get("group_names"),
                permissions=serializer.validated_data.get("permission_codenames"),
            )
        except ValidationError as e:
            return Response({"detail": str(e.message)}, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)

        return Response(
            {
                "id": str(role.id),
                "name": role.name,
                "description": role.description,
            },
            status=status.HTTP_201_CREATED,
        )

    def _resolve_brand(self, request):
        brand_id = request.headers.get("X-Brand-Account-ID")
        if not brand_id:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return BrandAccount.objects.get(id=brand_id)
        except BrandAccount.DoesNotExist:
            return Response({"detail": "Brand account not found."}, status=status.HTTP_400_BAD_REQUEST)


class CustomRoleDetailView(APIView):
    """GET /api/v1/rbac/custom-roles/<uuid:role_id>/ — role detail."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.services import CustomRoleService

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "id": str(role.id),
            "name": role.name,
            "description": role.description,
            "brand_account_id": str(role.brand_account_id),
            "attached_groups": list(role.attached_groups.values_list("name", flat=True)),
            "attached_permissions": [
                f"{p.content_type.app_label}.{p.codename}"
                for p in role.attached_permissions.select_related("content_type").all()
            ],
            "effective_permissions": list(CustomRoleService.get_role_effective_permissions(role)),
            "created_at": role.created_at,
            "updated_at": role.updated_at,
        })


class CustomRoleUpdateView(APIView):
    """PATCH /api/v1/rbac/custom-roles/<uuid:role_id>/ — update role."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def patch(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.serializers import CustomRoleUpdateSerializer
        from apps.rbac.services import CustomRoleService

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = CustomRoleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            role = CustomRoleService.update_role(
                admin_user=request.user,
                custom_role=role,
                name=serializer.validated_data.get("name"),
                description=serializer.validated_data.get("description"),
                groups=serializer.validated_data.get("group_names"),
                permissions=serializer.validated_data.get("permission_codenames"),
            )
        except ValidationError as e:
            return Response({"detail": str(e.message)}, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)

        return Response({"id": str(role.id), "name": role.name, "description": role.description})


class CustomRoleDeleteView(APIView):
    """DELETE /api/v1/rbac/custom-roles/<uuid:role_id>/ — soft-delete role."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def delete(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.services import CustomRoleService

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        CustomRoleService.delete_role(request.user, role)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CustomRoleAssignView(APIView):
    """POST /api/v1/rbac/custom-roles/<uuid:role_id>/assign/ — assign role to user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.serializers import CustomRoleAssignSerializer
        from apps.rbac.services import CustomRoleService

        brand_account = self._resolve_brand(request)
        if isinstance(brand_account, Response):
            return brand_account

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = CustomRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            target_user = User.objects.get(id=serializer.validated_data["user_id"])
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            CustomRoleService.assign_to_user(request.user, role, target_user, brand_account)
        except ValidationError as e:
            return Response({"detail": str(e.message)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"detail": "Role assigned."}, status=status.HTTP_201_CREATED)

    def _resolve_brand(self, request):
        brand_id = request.headers.get("X-Brand-Account-ID")
        if not brand_id:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return BrandAccount.objects.get(id=brand_id)
        except BrandAccount.DoesNotExist:
            return Response({"detail": "Brand account not found."}, status=status.HTTP_400_BAD_REQUEST)


class CustomRoleUnassignView(APIView):
    """POST /api/v1/rbac/custom-roles/<uuid:role_id>/unassign/ — unassign role from user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def post(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.serializers import CustomRoleAssignSerializer
        from apps.rbac.services import CustomRoleService

        brand_account = self._resolve_brand(request)
        if isinstance(brand_account, Response):
            return brand_account

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = CustomRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            target_user = User.objects.get(id=serializer.validated_data["user_id"])
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST)

        CustomRoleService.unassign_from_user(role, target_user, brand_account)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _resolve_brand(self, request):
        brand_id = request.headers.get("X-Brand-Account-ID")
        if not brand_id:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return BrandAccount.objects.get(id=brand_id)
        except BrandAccount.DoesNotExist:
            return Response({"detail": "Brand account not found."}, status=status.HTTP_400_BAD_REQUEST)


class CustomRoleUsersView(APIView):
    """GET /api/v1/rbac/custom-roles/<uuid:role_id>/users/ — users with this role."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request, role_id):
        from apps.rbac.models import CustomRole
        from apps.rbac.services import CustomRoleService

        try:
            role = CustomRole.objects.get(id=role_id)
        except CustomRole.DoesNotExist:
            return Response({"detail": "Custom role not found."}, status=status.HTTP_404_NOT_FOUND)

        users = CustomRoleService.get_role_users(role)
        data = [{"id": str(u.id), "email": u.email, "username": u.username} for u in users]
        return Response(data)


class UserCustomRolesView(APIView):
    """GET /api/v1/rbac/custom-roles/user/<uuid:user_id>/ — custom roles for a user."""

    def get_permissions(self):
        return [IsAuthenticated(), HasMinimumRole(ROLE_HIERARCHY["brand_admin"])]

    def get(self, request, user_id):
        from apps.rbac.services import CustomRoleService

        brand_account = self._resolve_brand(request)
        if isinstance(brand_account, Response):
            return brand_account

        try:
            target_user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_400_BAD_REQUEST)

        roles = CustomRoleService.get_user_custom_roles(target_user, brand_account)
        data = [{"id": str(r.id), "name": r.name, "description": r.description} for r in roles]
        return Response(data)

    def _resolve_brand(self, request):
        brand_id = request.headers.get("X-Brand-Account-ID")
        if not brand_id:
            return Response(
                {"detail": "Brand account not resolved. Provide X-Brand-Account-ID header."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return BrandAccount.objects.get(id=brand_id)
        except BrandAccount.DoesNotExist:
            return Response({"detail": "Brand account not found."}, status=status.HTTP_400_BAD_REQUEST)
