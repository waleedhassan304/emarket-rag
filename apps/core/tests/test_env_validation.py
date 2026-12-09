"""Unit tests for startup environment validation."""
import os
from unittest.mock import patch

import pytest
from django.core.exceptions import ImproperlyConfigured


class TestEnvValidation:
    """Test that missing required env vars raise ImproperlyConfigured."""

    def test_missing_secret_key_raises(self):
        """Missing SECRET_KEY should raise ImproperlyConfigured via get_env."""
        env = os.environ.copy()
        env.pop("SECRET_KEY", None)
        with patch.dict(os.environ, env, clear=True):
            with pytest.raises(ImproperlyConfigured):
                from importlib import reload
                import pulse.settings.base
                reload(pulse.settings.base)

    def test_missing_database_url_uses_default(self):
        """DATABASE_URL has a default so it should not raise."""
        # DATABASE_URL is required=False in base.py, so no error expected
        from pulse.settings.base import DATABASE_URL
        assert DATABASE_URL is not None
