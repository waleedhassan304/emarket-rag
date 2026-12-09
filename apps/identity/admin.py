from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.identity.models import BrandAccount, Outlet, User


@admin.register(User)
class PulseUserAdmin(UserAdmin):
    """Custom User admin with role and onboarding fields."""

    list_display = ("username", "email", "role", "requires_password_reset", "is_active", "date_joined")
    list_filter = ("role", "requires_password_reset", "is_active")
    search_fields = ("username", "email")
    fieldsets = UserAdmin.fieldsets + (
        ("Pulse Fields", {"fields": ("role", "phone", "requires_password_reset")}),
    )


@admin.register(BrandAccount)
class BrandAccountAdmin(admin.ModelAdmin):
    """BrandAccount admin with approval actions."""

    list_display = ("name", "owner", "onboarding_status", "num_outlets", "outlets_configured", "is_active", "created_at")
    list_filter = ("onboarding_status", "is_active", "outlets_configured")
    search_fields = ("name", "slug", "owner__username", "owner__email")
    readonly_fields = ("created_at", "updated_at")
    actions = ["approve_brands", "reject_brands"]

    @admin.action(description="Approve selected brands")
    def approve_brands(self, request, queryset):
        updated = queryset.filter(
            onboarding_status=BrandAccount.ONBOARDING_PENDING
        ).update(onboarding_status=BrandAccount.ONBOARDING_APPROVED)
        self.message_user(request, f"{updated} brand(s) approved.")

    @admin.action(description="Reject selected brands")
    def reject_brands(self, request, queryset):
        updated = queryset.filter(
            onboarding_status=BrandAccount.ONBOARDING_PENDING
        ).update(onboarding_status=BrandAccount.ONBOARDING_REJECTED)
        self.message_user(request, f"{updated} brand(s) rejected.")


@admin.register(Outlet)
class OutletAdmin(admin.ModelAdmin):
    """Outlet admin for managing brand outlets."""

    list_display = ("name", "brand_account", "user", "phone", "created_at")
    list_filter = ("brand_account",)
    search_fields = ("name", "user__username", "user__email", "brand_account__name")
    readonly_fields = ("created_at", "updated_at")
