# Requirements Document

## Introduction

This feature provides seed data migrations for the Pulse LMS platform. Each app receives a dedicated Django data migration that pre-populates essential records needed for development, testing, and initial deployment. This includes a platform superuser, RBAC groups and permissions, a default BrandAccount (organization), MobileAppConfig entries, and baseline data for all feature apps. The seed migrations follow the existing pattern established in `apps/core/migrations/0004_seed_periodic_tasks.py` — using `RunPython` with reversible operations and `get_or_create` for idempotency.

## Glossary

- **Seed_Migration**: A Django data migration using `RunPython` that inserts baseline records required for the system to function correctly in any environment.
- **Superuser**: A User record with `is_superuser=True`, `is_staff=True`, and `role="admin"` — provides full platform access for initial administration.
- **BrandAccount**: The multi-tenant organization entity that scopes data isolation across the platform.
- **RBAC_Group**: A Django `auth.Group` representing a role within the RBAC system, assignable via `UserOrganizationRole`.
- **MobileAppConfig**: Platform-specific (iOS/Android) configuration controlling version enforcement and maintenance mode.
- **Seed_Data_Command**: The `manage.py seed_data` management command that orchestrates seed migration execution for development environments.

## Requirements

### Requirement 1: Platform Superuser Seed

**User Story:** As a platform administrator, I want a superuser account created via seed migration, so that I can access the admin panel and API immediately after deployment.

#### Acceptance Criteria

1. WHEN the identity seed migration runs, THE Seed_Migration SHALL create a User with `username="admin"`, `email="admin@pulse.local"`, `is_superuser=True`, `is_staff=True`, and `role="admin"`.
2. WHEN a User with `username="admin"` already exists, THE Seed_Migration SHALL skip creation without raising an error.
3. THE Seed_Migration SHALL set the superuser password from the `SEED_SUPERUSER_PASSWORD` environment variable, defaulting to `"PulseAdmin123!"` when the variable is absent.
4. WHEN the migration is reversed, THE Seed_Migration SHALL delete only the User with `username="admin"` and `email="admin@pulse.local"`.

### Requirement 2: Default BrandAccount Seed

**User Story:** As a developer, I want a default BrandAccount created on first deployment, so that RBAC role assignments and multi-tenant queries have a valid organization to reference.

#### Acceptance Criteria

1. WHEN the identity seed migration runs, THE Seed_Migration SHALL create a BrandAccount with `name="Pulse Default"`, `slug="pulse-default"`, `is_active=True`, and `owner` set to the seeded superuser.
2. WHEN a BrandAccount with `slug="pulse-default"` already exists, THE Seed_Migration SHALL skip creation without raising an error.
3. WHEN the migration is reversed, THE Seed_Migration SHALL delete only the BrandAccount with `slug="pulse-default"`.

### Requirement 3: RBAC Groups and Permissions Seed

**User Story:** As a platform administrator, I want default RBAC groups created via seed migration, so that role assignments are available immediately without manual setup.

#### Acceptance Criteria

1. WHEN the RBAC seed migration runs, THE Seed_Migration SHALL create the following Django Groups: `"Platform Admin"`, `"Brand Admin"`, `"Brand Manager"`, `"Consumer"`.
2. WHEN any of the specified Groups already exist, THE Seed_Migration SHALL skip those Groups without raising an error.
3. WHEN the RBAC seed migration runs, THE Seed_Migration SHALL create a UserOrganizationRole assigning the seeded superuser to the `"Platform Admin"` group scoped to the default BrandAccount.
4. WHEN the migration is reversed, THE Seed_Migration SHALL delete only the Groups and UserOrganizationRole records created by the seed.

### Requirement 4: Mobile App Configuration Seed

**User Story:** As a mobile developer, I want default MobileAppConfig records seeded for iOS and Android, so that the `/api/v1/config/` endpoint returns valid responses without manual database setup.

#### Acceptance Criteria

1. WHEN the mobile seed migration runs, THE Seed_Migration SHALL create a MobileAppConfig for platform `"ios"` with `min_supported_version="1.0.0"`, `latest_version="1.0.0"`, and `maintenance_mode=False`.
2. WHEN the mobile seed migration runs, THE Seed_Migration SHALL create a MobileAppConfig for platform `"android"` with `min_supported_version="1.0.0"`, `latest_version="1.0.0"`, and `maintenance_mode=False`.
3. WHEN a MobileAppConfig for the specified platform already exists, THE Seed_Migration SHALL skip creation without raising an error.
4. WHEN the migration is reversed, THE Seed_Migration SHALL delete only the MobileAppConfig records with `min_supported_version="1.0.0"` and `latest_version="1.0.0"`.

### Requirement 5: Notification Defaults Seed

**User Story:** As a developer, I want default notification channel configurations seeded, so that the notification system has baseline settings for development and testing.

#### Acceptance Criteria

1. WHEN the notification seed migration runs, THE Seed_Migration SHALL create default notification preference records for channels: `"email"`, `"push"`, `"sms"`.
2. WHEN default notification preferences already exist, THE Seed_Migration SHALL skip creation without raising an error.
3. WHEN the migration is reversed, THE Seed_Migration SHALL delete only the notification preference records created by the seed.

### Requirement 6: Scheduler Periodic Tasks Verification

**User Story:** As a developer, I want assurance that periodic task seed data (already in `0004_seed_periodic_tasks`) remains consistent with any new seed migrations.

#### Acceptance Criteria

1. THE Seed_Migration for scheduler SHALL NOT duplicate periodic task records already created by `apps/core/migrations/0004_seed_periodic_tasks.py`.
2. WHEN additional scheduler seed data is needed beyond periodic tasks, THE Seed_Migration SHALL create records in a separate migration file with a dependency on `0004_seed_periodic_tasks`.

### Requirement 7: Idempotent Execution

**User Story:** As a DevOps engineer, I want all seed migrations to be idempotent, so that running them multiple times (e.g., in CI pipelines) never produces duplicate data or errors.

#### Acceptance Criteria

1. THE Seed_Migration SHALL use `get_or_create` or existence checks for every record insertion.
2. WHEN a seed migration is executed on a database that already contains the seeded records, THE Seed_Migration SHALL complete without error and without creating duplicate records.
3. THE Seed_Migration SHALL produce deterministic UUIDs or use natural key lookups (slug, username, platform) to identify existing records.

### Requirement 8: Reversible Migrations

**User Story:** As a developer, I want all seed migrations to be reversible, so that I can cleanly undo seed data during development or testing.

#### Acceptance Criteria

1. THE Seed_Migration SHALL provide a reverse function for each `RunPython` operation.
2. WHEN a seed migration is reversed, THE Seed_Migration SHALL delete only records that the forward migration created, identified by their natural keys.
3. IF a record referenced by the reverse function does not exist, THEN THE Seed_Migration SHALL skip deletion without raising an error.

### Requirement 9: Seed Data Management Command

**User Story:** As a developer, I want a single management command that runs all seed migrations in the correct order, so that I can quickly bootstrap a development database.

#### Acceptance Criteria

1. WHEN `manage.py seed_data` is executed, THE Seed_Data_Command SHALL run all seed migrations across all apps in dependency order.
2. THE Seed_Data_Command SHALL print a summary of created vs. skipped records for each app.
3. IF any seed migration fails, THEN THE Seed_Data_Command SHALL log the error with the app name and continue processing remaining apps.
4. THE Seed_Data_Command SHALL accept a `--reset` flag that reverses all seed migrations before re-running them.

### Requirement 10: Environment-Aware Defaults

**User Story:** As a DevOps engineer, I want seed data values to be configurable via environment variables, so that different environments (dev, staging, production) can use appropriate defaults.

#### Acceptance Criteria

1. THE Seed_Migration SHALL read the superuser password from the `SEED_SUPERUSER_PASSWORD` environment variable.
2. THE Seed_Migration SHALL read the default BrandAccount name from the `SEED_BRAND_NAME` environment variable, defaulting to `"Pulse Default"` when absent.
3. WHEN running in a production environment (detected via `DJANGO_ENV=production`), THE Seed_Migration SHALL skip demo/test data and only create essential system records (Groups, superuser).
