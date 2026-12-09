# Implementation Plan: Brand Product Entry & GCS Ingestion UI

**Spec ID:** brand-product-ingestion-ui
**Date:** 2026-08-31
**Status:** Not Started

## Overview

A thin Django server-rendered app (`apps/brand_portal_ui`, mounted at `/portal/`) lets a brand owner log in (email+password+MFA), enter products on a Products tab, and submit them into the existing `ai_service` batch ingestion pipeline so embeddings are staged to GCS. The only behavioral change to existing code is extracting `stage_and_enqueue_batch` from `BatchEmbedIngestAPIView` into a shared service so both the API and the portal use one ingestion path. No new models or migrations. Two seeded brands (BrewHaus, Daily Grind) are made login-ready via a management command.

## Task Dependency Graph

```json
{
  "waves": [
    { "wave": 1, "tasks": ["1", "2"], "parallel": false },
    { "wave": 2, "tasks": ["3", "4", "5", "6"], "parallel": true },
    { "wave": 3, "tasks": ["7", "8"], "parallel": true },
    { "wave": 4, "tasks": ["9", "10", "11"], "parallel": true },
    { "wave": 5, "tasks": ["12"], "parallel": false },
    { "wave": 6, "tasks": ["13", "14", "15", "16"], "parallel": true },
    { "wave": 7, "tasks": ["17"], "parallel": false }
  ],
  "notes": "Wave 1 refactors the shared ingestion service (single file). Wave 2 scaffolds the app + wiring. Waves 3-4 build forms/adapter then views/templates. Wave 5 seeds brands. Wave 6 tests. Wave 7 verifies."
}
```

## Tasks

- [x] 1. Create `apps/ai_service/services.py::stage_and_enqueue_batch(brand_account, items) -> IngestionRun` by extracting the create-run + GCS-upload + enqueue logic from `BatchEmbedIngestAPIView.post` (create `IngestionRun` with `TRIGGER_BATCH_API`, upload input JSON to `catalog-ingestion/batch-input/{brand}/{run}.json`, enqueue `batch_embed_and_ingest.delay`, set `task_id`; raise on storage failure)
- [x] 2. Refactor `BatchEmbedIngestAPIView.post` to call `stage_and_enqueue_batch` and map result/exception to 202/502 — no behavioral change to the API response
- [x] 3. Create app package `apps/brand_portal_ui/__init__.py` and `apps.py` (`BrandPortalUiConfig`)
- [x] 4. Add `apps.brand_portal_ui` to `INSTALLED_APPS` in pulse settings
- [x] 5. Add `path("portal/", include("apps.brand_portal_ui.web_urls"))` to `pulse/urls.py`
- [x] 6. Create `apps/brand_portal_ui/web_urls.py` with routes: login, mfa, products, runs/<uuid>, logout (namespace `brand_portal_ui`)
- [x] 7. Create `apps/brand_portal_ui/forms.py`: `LoginForm`, `MFAForm`, `ProductEntryForm` + formset (name, description, category_path, external_key, in_stock, attributes)
- [x] 8. Create `apps/brand_portal_ui/adapters.py::product_rows_to_batch_items(brand_account, rows)` building `id=f"{brand.id}:{external_key}"`, newline-joined `text`, `metadata` dict; validate via `BatchEmbedRequestSerializer`
- [-] 9. Create `apps/brand_portal_ui/views.py`: `LoginView`, `MFAView`, `ProductsView`, `RunStatusView`, `LogoutView` — session-guarded; login stashes `mfa_token`; MFA verifies TOTP via `TOTPService` and mints JWT via `PulseTokenObtainSerializer`, storing `access_token`+`brand_account_id` in session; products POST calls the shared service guarded by `vector_store_available()`; run status reads `IngestionRun` scoped to the session brand. Resolve `brand_account` server-side only
- [-] 10. Create templates `apps/brand_portal_ui/templates/brand_portal_ui/`: `base.html`, `login.html`, `mfa.html`, `products.html`, `run_status.html` (CSRF on POST forms; no tokens rendered)
- [-] 11. Create `apps/brand_portal_ui/management/commands/seed_portal_brands.py`: for both brand owners set known password, clear `requires_password_reset`, ensure `onboarding_status=approved`, ensure >=1 outlet (`outlets_configured` true), enroll fixed TOTP secret via `TOTPService`; print email, password, brand UUID, `otpauth://` URI, current code (sandbox-only note)
- [ ] 12. Wire the app together: confirm `web_urls.py`, views, forms, adapter, templates resolve and import cleanly (`manage.py check`)
- [ ] 13. Adapter unit test: rows -> correct `{id,text,metadata}`; brand-prefixed id; passes `BatchEmbedRequestSerializer`
- [ ] 14. View tests: unauthenticated `/portal/products/` redirects to login; login->MFA->products happy path (TOTP/JWT mocked); ingestion service mocked to assert session brand used, never form-supplied brand
- [ ] 15. Service test: `stage_and_enqueue_batch` with GCS bucket + `batch_embed_and_ingest.delay` mocked; asserts `IngestionRun` created with `TRIGGER_BATCH_API` and input blob path; 502/FAILED path on upload error
- [ ] 16. Cross-brand isolation test: brand A session cannot create a brand B run; runs list scoped to session brand
- [ ] 17. Full verification: `manage.py check`; Properties 1-5 verified; existing `ai_service` batch API tests still pass; `docker compose exec web python manage.py test apps.brand_portal_ui apps.ai_service`; end-to-end in Docker (seed brands, log in as each, enter products, submit, confirm `IngestionRun` succeeded and `staging_uri` points to GCS)

## Notes

- Only one behavioral touch to existing app code: extracting `stage_and_enqueue_batch` (pure refactor; avoids a parallel ingestion path).
- Danger-zone edits limited to one `INSTALLED_APPS` entry and one `pulse/urls.py` include line.
- Printing TOTP secrets/passwords is sandbox-only, for the two seeded test brands; documented in the command output.
- No new models or migrations; `IngestionRun` is reused for status.
- Requires GCS/Vertex available or the portal surfaces the honest 503 reason (same as the API).
