"""Custom DRF throttle classes for Pulse rate limiting."""
from rest_framework.throttling import SimpleRateThrottle


class AuthThrottle(SimpleRateThrottle):
    """Rate limit auth attempts: 10/min per IP."""

    scope = "auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }


class IntentCreateThrottle(SimpleRateThrottle):
    """Rate limit intent creation: 10/hr per user."""

    scope = "intent_create"

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            ident = str(request.user.pk)
        else:
            ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OfferCreateThrottle(SimpleRateThrottle):
    """Rate limit offer creation: 1000/hr per brand."""

    scope = "offer_create"

    def get_cache_key(self, request, view):
        brand_id = None
        if hasattr(request, "auth") and isinstance(request.auth, dict):
            brand_id = request.auth.get("brand_account_id")
        if not brand_id and request.user and request.user.is_authenticated:
            brand_id = getattr(request.user, "brand_account_id", None)
        ident = str(brand_id) if brand_id else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}
