"""Unit tests for RBAC admin registration — Task 10.2."""
import pytest
from django.contrib import admin

from apps.rbac.admin import UserOrganizationRoleAdmin, UserOrganizationRoleInline
from apps.rbac.models import UserOrganizationRole


@pytest.mark.django_db
class TestAdminRegistration:
    """Verify admin is configured correctly."""

    def test_model_registered_in_admin(self):
        """UserOrganizationRole is registered in Django Admin."""
        assert UserOrganizationRole in admin.site._registry

    def test_list_display_configured(self):
        """Admin has expected list_display fields."""
        model_admin = admin.site._registry[UserOrganizationRole]
        assert "user" in model_admin.list_display
        assert "group" in model_admin.list_display
        assert "brand_account" in model_admin.list_display
        assert "is_active" in model_admin.list_display

    def test_list_filter_configured(self):
        """Admin has expected list_filter fields."""
        model_admin = admin.site._registry[UserOrganizationRole]
        assert "group" in model_admin.list_filter
        assert "is_active" in model_admin.list_filter

    def test_bulk_actions_exist(self):
        """Admin has activate and deactivate actions."""
        model_admin = admin.site._registry[UserOrganizationRole]
        action_names = [a.__name__ if callable(a) else a for a in model_admin.actions]
        assert "activate_roles" in action_names
        assert "deactivate_roles" in action_names

    def test_inline_configured(self):
        """UserOrganizationRoleInline is a TabularInline."""
        assert UserOrganizationRoleInline.model == UserOrganizationRole
        assert UserOrganizationRoleInline.extra == 0
