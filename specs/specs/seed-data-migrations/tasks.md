# Implementation Plan: Seed Data Migrations

## Overview

Create hand-written Django data migrations (`RunPython`) for identity, RBAC, and mobile apps — seeding a superuser, default BrandAccount, RBAC groups, role assignment, and mobile app configs. Refactor the existing `seed_data` management command to orchestrate all seeds with `--reset` support and per-app error handling. All migrations follow the idempotent, reversible pattern from `apps/core/migrations/0004_seed_periodic_tasks.py`.

## Tasks

- [x] 1. Create identity seed migration
  - [x] 1.1 Create `apps/identity/migrations/0003_seed_superuser_and_brand.py`
    - Implement `seed_identity` forward function: create admin User via `get_or_create`, set password from `SEED_SUPERUSER_PASSWORD` env var (default `PulseAdmin123!`), create BrandAccount `pulse-default` with name from `SEED_BRAND_NAME` (default `Pulse Default`) — skip BrandAccount in production (`DJANGO_ENV=production`)
    - Implement `reverse_identity` function: delete BrandAccount by slug, delete User by username+email
    - Define `Migration` class with dependency on `("identity", "0002_trusteddevice_totpdevice")`
    - Use `apps.get_model()` for historical model access
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3, 7.1, 7.2, 8.1, 8.2, 8.3, 10.1, 10.2, 10.3_

  - [x]* 1.2 Write unit tests for identity seed migration
    - Test forward creates superuser with correct attributes
    - Test forward skips when admin user already exists (idempotency)
    - Test BrandAccount is skipped when `DJANGO_ENV=production`
    - Test reverse deletes only seeded records
    - Test reverse is safe when records don't exist
    - _Requirements: 1.1, 1.2, 1.4, 2.1, 2.2, 2.3, 7.1, 7.2, 8.2, 8.3, 10.3_

- [x] 2. Create RBAC seed migration
  - [x] 2.1 Create `apps/rbac/migrations/0002_seed_groups_and_roles.py`
    - Define `RBAC_GROUPS` list: `["consumer", "brand_staff", "brand_admin", "brand_owner", "platform_admin"]`
    - Implement `seed_rbac` forward function: create all Groups via `get_or_create`, assign superuser to `platform_admin` group via `UserOrganizationRole` scoped to `pulse-default` BrandAccount — skip role assignment in production
    - Implement `reverse_rbac` function: delete UserOrganizationRole for admin/platform_admin, delete all RBAC groups
    - Define `Migration` class with dependencies on `("rbac", "0001_initial")` and `("identity", "0003_seed_superuser_and_brand")`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 7.1, 7.2, 8.1, 8.2, 8.3, 10.3_

  - [x]* 2.2 Write unit tests for RBAC seed migration
    - Test forward creates all 5 groups
    - Test forward skips existing groups (idempotency)
    - Test UserOrganizationRole is created for admin user
    - Test role assignment is skipped when `DJANGO_ENV=production`
    - Test reverse deletes groups and role assignment
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 7.1, 7.2, 8.2, 8.3, 10.3_

- [x] 3. Create mobile seed migration
  - [x] 3.1 Create `apps/mobile/migrations/0002_seed_app_config.py`
    - Implement `seed_mobile_config` forward function: create iOS and Android `MobileAppConfig` via `get_or_create` with `min_supported_version="1.0.0"`, `latest_version="1.0.0"`, `maintenance_mode=False` — skip entirely in production
    - Implement `reverse_mobile_config` function: delete MobileAppConfig for `ios` and `android` platforms
    - Define `Migration` class with dependency on `("mobile", "0001_initial")`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 7.1, 7.2, 8.1, 8.2, 8.3, 10.3_

  - [x]* 3.2 Write unit tests for mobile seed migration
    - Test forward creates iOS and Android configs
    - Test forward skips when configs already exist (idempotency)
    - Test forward skips entirely when `DJANGO_ENV=production`
    - Test reverse deletes only seeded configs
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 7.1, 7.2, 8.2, 8.3, 10.3_

- [x] 4. Checkpoint - Verify migrations apply cleanly
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Refactor seed_data management command
  - [x] 5.1 Rewrite `apps/core/management/commands/seed_data.py`
    - Replace existing test-data-only implementation with the registry-based orchestrator from the design
    - Define `SEED_REGISTRY` list referencing all seed migration modules and their forward/reverse function names
    - Add `--reset` argument that reverses all seeds in reverse order before re-running forward
    - Implement `_run_seed` helper: import module dynamically, call function inside `transaction.atomic()`, print success/failure per app
    - Catch exceptions per-app and continue processing remaining apps
    - Print summary of results
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [x]* 5.2 Write unit tests for seed_data management command
    - Test command runs all seeds in order
    - Test `--reset` reverses then re-runs seeds
    - Test command continues when one seed fails
    - Test output includes per-app status
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

- [x] 6. Final checkpoint - Ensure all migrations and command work end-to-end
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Notification defaults (Requirement 5) are deferred — no model exists yet
- Scheduler verification (Requirement 6) requires no changes — `0004_seed_periodic_tasks` already exists
- RBAC group names use existing constants from `rbac/constants.py` (snake_case), not the display names in requirements
- All migrations are hand-written `RunPython` (not auto-generated schema migrations)
- The existing `seed_data.py` command is fully replaced, not patched

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "3.1"] },
    { "id": 1, "tasks": ["1.2", "2.1", "3.2"] },
    { "id": 2, "tasks": ["2.2", "5.1"] },
    { "id": 3, "tasks": ["5.2"] }
  ]
}
```
