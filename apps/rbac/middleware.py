"""RBAC Middleware — attach role context to authenticated requests."""
import logging

from django.utils.deprecation import MiddlewareMixin

from apps.identity.models import BrandAccount

logger = logging.getLogger(__name__)


class RBACMiddleware(MiddlewareMixin):
    """Attach role context to authenticated requests."""

    def process_request(self, request):
        if not hasattr(request, "user") or not request.user.is_authenticated:
            request.user_roles = set()
            request.brand_account = None
            return

        # Get user's group names
        request.user_roles = set(
            request.user.groups.values_list("name", flat=True)
        )

        # Resolve brand_account from JWT claim or header
        brand_account_id = self._extract_brand_account_id(request)
        request.brand_account = self._resolve_brand_account(brand_account_id)

    def _extract_brand_account_id(self, request):
        """Extract brand_account_id from JWT payload or X-Brand-Account-ID header."""
        # Try JWT payload first
        if hasattr(request, "auth") and request.auth:
            brand_id = request.auth.get("brand_account_id")
            if brand_id:
                return brand_id

        # Fallback to header
        return request.headers.get("X-Brand-Account-ID")

    def _resolve_brand_account(self, brand_account_id):
        """Resolve brand_account_id to a BrandAccount instance."""
        if not brand_account_id:
            return None
        try:
            return BrandAccount.objects.get(id=brand_account_id, is_active=True)
        except (BrandAccount.DoesNotExist, ValueError, TypeError):
            return None
        except Exception:
            return None
