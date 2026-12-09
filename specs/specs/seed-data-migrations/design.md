# Design: Seed Data Migrations

**Spec ID:** seed-data-migrations
**Date:** 2026-07-02
**Status:** Draft

## Overview

Each app that needs baseline data gets a new data migration file using Django's `RunPython` operation. The migrations follow the pattern established in `apps/core/migrations/0004_seed_periodic_tasks.py` — `get_or_create` for idempotency, a paired reverse function for rollback, and `apps.get_model()` for historical model access.

A refactored `manage.py seed_data` management command orchestrates all seed migrations, provides summary output, and supports `--reset` for development re-seeding.

## Database Changes

No schema changes. All migrations are data-only (`RunPython`).

## New Migration Files

### `apps/identity/migrations/0003_seed_superuser_and_brand.py`

- **Forward:** Creates `User` (admin superuser) and `BrandAccount` (pulse-default)
- **Reverse:** Deletes both by natural key
- **Dependencies:** `("identity", "0002_trusteddevice_totpdevice")`

```python
def seed_identity(apps, schema_editor):
    """Create platform superuser and default BrandAccount."""
    import os
    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")

    env = os.environ.get("DJANGO_ENV", "development")
    password = os.environ.get("SEED_SUPERUSER_PASSWORD", "PulseAdmin123!")
    brand_name = os.environ.get("SEED_BRAND_NAME", "Pulse Default")

    # Superuser
    user, created = User.objects.get_or_create(
        username="admin",
        defaults={
            "email": "admin@pulse.local",
            "is_superuser": True,
            "is_staff": True,
            "role": "admin",
        },
    )
    if created:
        user.set_password(password)
        user.save()

    # Default BrandAccount (skip in production)
    if env != "production":
        BrandAccount.objects.get_or_create(
            slug="pulse-default",
            defaults={
                "name": brand_name,
                "is_active": True,
                "owner": user,
            },
        )


def reverse_identity(apps, schema_editor):
    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")

    BrandAccount.objects.filter(slug="pulse-default").delete()
    User.objects.filter(username="admin", email="admin@pulse.local").delete()
```

### `apps/rbac/migrations/0002_seed_groups_and_roles.py`

- **Forward:** Creates Django Groups for each RBAC role and assigns superuser to `platform_admin` group scoped to default brand
- **Reverse:** Deletes created Groups and UserOrganizationRole
- **Dependencies:** `("rbac", "0001_initial")`, `("identity", "0003_seed_superuser_and_brand")`

```python
RBAC_GROUPS = ["consumer", "brand_staff", "brand_admin", "brand_owner", "platform_admin"]

def seed_rbac(apps, schema_editor):
    import os
    Group = apps.get_model("auth", "Group")
    User = apps.get_model("identity", "User")
    BrandAccount = apps.get_model("identity", "BrandAccount")
    UserOrganizationRole = apps.get_model("rbac", "UserOrganizationRole")

    env = os.environ.get("DJANGO_ENV", "development")

    # Create groups (always — even in production)
    for group_name in RBAC_GROUPS:
        Group.objects.get_or_create(name=group_name)

    # Assign superuser to platform_admin (skip in production)
    if env != "production":
        try:
            admin_user = User.objects.get(username="admin")
            brand = BrandAccount.objects.get(slug="pulse-default")
            platform_admin_group = Group.objects.get(name="platform_admin")
            UserOrganizationRole.objects.get_or_create(
                user=admin_user,
                group=platform_admin_group,
                brand_account=brand,
                defaults={"is_active": True},
            )
        except (User.DoesNotExist, BrandAccount.DoesNotExist):
            pass  # identity seed not yet applied; skip role assignment


def reverse_rbac(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    UserOrganizationRole = apps.get_model("rbac", "UserOrganizationRole")

    UserOrganizationRole.objects.filter(
        user__username="admin",
        group__name="platform_admin",
    ).delete()
    Group.objects.filter(name__in=RBAC_GROUPS).delete()
```

### `apps/mobile/migrations/0002_seed_app_config.py`

- **Forward:** Creates iOS and Android MobileAppConfig records
- **Reverse:** Deletes by platform key
- **Dependencies:** `("mobile", "0001_initial")`

```python
def seed_mobile_config(apps, schema_editor):
    import os
    MobileAppConfig = apps.get_model("mobile", "MobileAppConfig")

    env = os.environ.get("DJANGO_ENV", "development")
    if env == "production":
        return  # skip demo config in production

    configs = [
        {"platform": "ios", "min_supported_version": "1.0.0", "latest_version": "1.0.0", "maintenance_mode": False},
        {"platform": "android", "min_supported_version": "1.0.0", "latest_version": "1.0.0", "maintenance_mode": False},
    ]
    for cfg in configs:
        MobileAppConfig.objects.get_or_create(platform=cfg["platform"], defaults=cfg)


def reverse_mobile_config(apps, schema_editor):
    MobileAppConfig = apps.get_model("mobile", "MobileAppConfig")
    MobileAppConfig.objects.filter(platform__in=["ios", "android"]).delete()
```

## Notification Defaults — Deferred

> **Design Decision:** The notification app currently only has `FCMDevice` (device registration). There is no `NotificationPreference` or channel configuration model. Requirement 5 (notification channel defaults) will be addressed when a `NotificationPreference` model is created as part of a future feature. No migration file is created for this app now.

## API Changes

None. Seed migrations are database-only.

## Management Command Refactor

### `apps/core/management/commands/seed_data.py`

Refactor the existing command to:

1. Import and call each seed function directly (migrations themselves run via `manage.py migrate`)
2. Accept `--reset` flag to reverse then re-forward all seeds
3. Print per-app summary (created vs. skipped)
4. Catch exceptions per-app and continue processing remaining apps

```python
"""Seed database with baseline data for development."""
import os
from django.apps import apps as django_apps
from django.core.management.base import BaseCommand
from django.db import transaction


SEED_REGISTRY = [
    ("identity", "apps.identity.migrations.0003_seed_superuser_and_brand", "seed_identity", "reverse_identity"),
    ("rbac", "apps.rbac.migrations.0002_seed_groups_and_roles", "seed_rbac", "reverse_rbac"),
    ("mobile", "apps.mobile.migrations.0002_seed_app_config", "seed_mobile_config", "reverse_mobile_config"),
    ("core", "apps.core.migrations.0004_seed_periodic_tasks", "seed_periodic_tasks", "reverse_seed"),
]


class Command(BaseCommand):
    help = "Run all seed data functions for development bootstrapping."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Reverse all seeds before re-running")

    def handle(self, *args, **options):
        from importlib import import_module

        if options["reset"]:
            self.stdout.write("Reversing all seeds...")
            for app_label, module_path, _, reverse_fn_name in reversed(SEED_REGISTRY):
                self._run_seed(app_label, module_path, reverse_fn_name, action="reverse")
            self.stdout.write("")

        self.stdout.write("Running seeds...")
        for app_label, module_path, forward_fn_name, _ in SEED_REGISTRY:
            self._run_seed(app_label, module_path, forward_fn_name, action="forward")

        self.stdout.write(self.style.SUCCESS("\nSeed complete."))

    def _run_seed(self, app_label, module_path, fn_name, action):
        from importlib import import_module
        try:
            module = import_module(module_path)
            fn = getattr(module, fn_name)
            with transaction.atomic():
                fn(django_apps, None)
            self.stdout.write(self.style.SUCCESS(f"  [{action}] {app_label}: OK"))
        except Exception as e:
            self.stderr.write(self.style.ERROR(f"  [{action}] {app_label}: FAILED - {e}"))
```

## Environment-Aware Behavior

| Environment Variable | Default | Purpose |
|---|---|---|
| `DJANGO_ENV` | `"development"` | Controls whether demo/test records are created |
| `SEED_SUPERUSER_PASSWORD` | `"PulseAdmin123!"` | Superuser initial password |
| `SEED_BRAND_NAME` | `"Pulse Default"` | Default BrandAccount name |

**Production behavior (`DJANGO_ENV=production`):**
- Superuser is ALWAYS created (essential system record)
- RBAC Groups are ALWAYS created (essential system records)
- BrandAccount, MobileAppConfig, and UserOrganizationRole assignment are SKIPPED

## Permissions & Auth

No new permissions. The superuser gets full access via `is_superuser=True`. RBAC group assignments use the existing `UserOrganizationRole` model.

## Celery Tasks

None.

## Elasticsearch Changes

None.

## Integration Changes

None.

## Execution Order & Dependencies

```
apps/identity/0003_seed_superuser_and_brand
    ↓ (depends on: identity 0002)
apps/rbac/0002_seed_groups_and_roles
    ↓ (depends on: rbac 0001 + identity 0003)
apps/mobile/0002_seed_app_config
    (depends on: mobile 0001 — independent of identity/rbac)
apps/core/0004_seed_periodic_tasks
    (already exists — no changes)
```

The `seed_data` management command calls them in this order. `manage.py migrate` handles the dependency graph automatically for the migration files themselves.

## Deferred Items

| Requirement | Reason | Resolution |
|---|---|---|
| Req 5: Notification Defaults | No `NotificationPreference` model exists yet | Create when notification preferences feature is built |
| Req 6: Scheduler verification | `0004_seed_periodic_tasks` already exists and is not duplicated | No additional migration needed |

## RBAC Group Names

The requirements specified `"Platform Admin"`, `"Brand Admin"`, `"Brand Manager"`, `"Consumer"` — but the existing `rbac/constants.py` defines roles as: `consumer`, `brand_staff`, `brand_admin`, `brand_owner`, `platform_admin`. The seed will use the **existing constant names** to stay consistent with the codebase's RBAC system.

## Testing Strategy

- Property-based tests verifying idempotency (existing `TestSeedDataIdempotency` in graph Community 24)
- Unit tests for `seed_data` command with `--reset` flag
- Verify production environment skips demo data
