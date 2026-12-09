"""Unit tests for apps.core.throttles module."""
from unittest.mock import MagicMock

import pytest

from apps.core.throttles import AuthThrottle, IntentCreateThrottle, OfferCreateThrottle


class TestAuthThrottle:
    """Test AuthThrottle uses IP as cache key."""

    def test_cache_key_uses_ip(self):
        throttle = AuthThrottle()
        throttle.rate = "10/minute"
        throttle.num_requests = 10
        throttle.duration = 60
        request = MagicMock()
        request.META = {"REMOTE_ADDR": "192.168.1.1", "HTTP_X_FORWARDED_FOR": ""}
        throttle.get_ident = MagicMock(return_value="192.168.1.1")
        key = throttle.get_cache_key(request, None)
        assert "auth" in key
        assert "192.168.1.1" in key


class TestIntentCreateThrottle:
    """Test IntentCreateThrottle uses user PK or IP."""

    def test_authenticated_user_uses_pk(self):
        throttle = IntentCreateThrottle()
        throttle.rate = "10/hour"
        throttle.num_requests = 10
        throttle.duration = 3600
        request = MagicMock()
        request.user.is_authenticated = True
        request.user.pk = 42
        key = throttle.get_cache_key(request, None)
        assert "intent_create" in key
        assert "42" in key

    def test_anonymous_user_uses_ip(self):
        throttle = IntentCreateThrottle()
        throttle.rate = "10/hour"
        throttle.num_requests = 10
        throttle.duration = 3600
        request = MagicMock()
        request.user.is_authenticated = False
        request.user.__bool__ = MagicMock(return_value=True)
        throttle.get_ident = MagicMock(return_value="10.0.0.1")
        key = throttle.get_cache_key(request, None)
        assert "intent_create" in key
        assert "10.0.0.1" in key


class TestOfferCreateThrottle:
    """Test OfferCreateThrottle uses brand_account_id or IP."""

    def test_uses_brand_id_from_auth_dict(self):
        throttle = OfferCreateThrottle()
        throttle.rate = "1000/hour"
        throttle.num_requests = 1000
        throttle.duration = 3600
        request = MagicMock()
        request.auth = {"brand_account_id": "brand-uuid-123"}
        request.user.is_authenticated = True
        key = throttle.get_cache_key(request, None)
        assert "offer_create" in key
        assert "brand-uuid-123" in key

    def test_falls_back_to_ip(self):
        throttle = OfferCreateThrottle()
        throttle.rate = "1000/hour"
        throttle.num_requests = 1000
        throttle.duration = 3600
        request = MagicMock()
        request.auth = None
        request.user.is_authenticated = True
        request.user.brand_account_id = None
        throttle.get_ident = MagicMock(return_value="10.0.0.2")
        key = throttle.get_cache_key(request, None)
        assert "offer_create" in key
        assert "10.0.0.2" in key
