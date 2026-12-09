"""Seed RBAC groups and assign superuser to platform_admin role."""
import os

from django.db import migrations

RBAC_GROUPS = ["consumer", "brand_staff", "brand_admin", "brand_owner", "platform_admin"]


def seed_rbac(apps, schema_editor):
    """Create RBAC groups and assign superuser to platform_admin."""
    Group = apps.get_model("auth", "Group")
    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")
    UserOrganizationRole = apps.get_model("rbac", "UserOrganizationRole")

    env = os.environ.get("DJANGO_ENV", "development")

    # Create groups (always — even in production)
    for group_name in RBAC_GROUPS:
        Group.objects.get_or_create(name=group_name)

    # Assign users to their respective roles (skip in production)
    if env != "production":
        try:
            brand = BrandAccount.objects.get(slug="pulse-default")
            role_assignments = [
                ("admin", "platform_admin"),
                ("brand_owner", "brand_owner"),
                ("brand_admin", "brand_admin"),
                ("brand_staff", "brand_staff"),
                ("consumer", "consumer"),
            ]
            for username, group_name in role_assignments:
                try:
                    u = User.objects.get(username=username)
                    g = Group.objects.get(name=group_name)
                    UserOrganizationRole.objects.get_or_create(
                        user=u,
                        group=g,
                        brand_account=brand,
                        defaults={"is_active": True},
                    )
                except User.DoesNotExist:
                    pass
        except BrandAccount.DoesNotExist:
            pass  # identity seed not yet applied; skip role assignments


def reverse_rbac(apps, schema_editor):
    """Remove seeded RBAC groups and role assignments."""
    Group = apps.get_model("auth", "Group")
    UserOrganizationRole = apps.get_model("rbac", "UserOrganizationRole")

    UserOrganizationRole.objects.filter(
        user__username__in=["admin", "brand_owner", "brand_admin", "brand_staff", "consumer"],
        group__name__in=RBAC_GROUPS,
    ).delete()
    Group.objects.filter(name__in=RBAC_GROUPS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("rbac", "0001_initial"),
        ("identity", "0003_seed_superuser_and_brand"),
    ]

    operations = [
        migrations.RunPython(seed_rbac, reverse_rbac),
    ]
