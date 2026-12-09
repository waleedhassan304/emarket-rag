# Design: Brand Product Entry & GCS Ingestion UI

**Spec ID:** brand-product-ingestion-ui
**Date:** 2026-08-31
**Status:** Draft

## Overview

A thin Django server-rendered app, `apps/brand_portal_ui`, mounted at `/portal/`, gives a brand owner a browser flow: **login (email+password) -> MFA (6-digit TOTP) -> Products tab (enter products) -> submit -> embeddings staged to GCS -> run status**.

The UI does not re-implement auth or ingestion. It drives the *existing* primitives:

- Auth: `LoginAPIView` handshake semantics (credentials -> MFA challenge -> TOTP verify -> JWT), reused server-side.
- Ingestion: the exact flow of `BatchEmbedIngestAPIView` — build `{id, text, metadata}` items -> stage input JSON to GCS -> enqueue `batch_embed_and_ingest` -> embeddings JSONL to GCS. Status via `IngestionRun`.

Design decisions (approved):
1. **Server-side JWT+MFA handshake**, tokens stashed in the Django session. Ingestion is invoked server-side by calling the same code path the API uses (shared service function), passing the resolved `brand_account`. Existing `OnboardingGateMiddleware` / RBAC behavior is preserved, not bypassed.
2. **Seeded fixed TOTP secret** per brand owner; login page has a real code step. A management command prints the `otpauth://` URI + current code for the tester.
3. **New app `apps/brand_portal_ui`** (templates + template views + web urls).
4. **Fire-and-forget**: form rows -> batch items -> existing ingestion -> GCS. No new catalog model.

## Architecture

```
Browser
  |  GET /portal/login/            -> login.html (email, password)
  |  POST /portal/login/           -> authenticate; brand/admin => mfa_token in session,
  |                                   redirect to /portal/mfa/
  |  GET /portal/mfa/              -> mfa.html (6-digit code)
  |  POST /portal/mfa/             -> verify TOTP via TOTPService + mfa_token; mint JWT
  |                                   (PulseTokenObtainSerializer); store access token +
  |                                   brand_account_id in Django session; redirect /portal/products/
  |  GET /portal/products/         -> products.html (entry form + this brand recent runs)
  |  POST /portal/products/        -> build batch items, call stage_and_enqueue_batch,
  |                                   redirect to /portal/runs/<run_id>/
  |  GET /portal/runs/<run_id>/    -> run_status.html (poll IngestionRun status/counts/staging_uri)
```

Brand context: on MFA success, persist `session["brand_account_id"]` from the user owned/related `BrandAccount`. Portal views resolve `brand_account` server-side; it is never taken from the form.

Component layering:

- Presentation: templates under `apps/brand_portal_ui/templates/brand_portal_ui/`.
- Web views: `apps/brand_portal_ui/views.py` (thin, session-guarded template views).
- Adapter: `apps/brand_portal_ui/adapters.py` (product rows -> validated batch items).
- Shared ingestion service: `apps/ai_service/services.py::stage_and_enqueue_batch` (extracted from the existing API view; used by both API and portal).
- Existing infra reused unchanged: `TOTPService`, `PulseTokenObtainSerializer`, `connection.get_bucket`/`vector_store_available`, `batch_embed_and_ingest`, `IngestionRun`, `BatchEmbedRequestSerializer`.

## Components and Interfaces

New app `apps/brand_portal_ui`:

- `apps.py` — `BrandPortalUiConfig`.
- `views.py` — `LoginView` (GET/POST), `MFAView` (GET/POST), `ProductsView` (GET/POST), `RunStatusView` (GET), `LogoutView` (POST). Session-guarded; delegate to forms/adapter/service.
- `forms.py` — `LoginForm`, `MFAForm`, `ProductEntryForm` + formset for product rows.
- `adapters.py` — `product_rows_to_batch_items(brand_account, rows) -> list[dict]`; validates via `BatchEmbedRequestSerializer`, then calls `ai_service.services.stage_and_enqueue_batch`.
- `web_urls.py` — `/portal/` routes (namespaced `brand_portal_ui`).
- `templates/brand_portal_ui/`: `base.html`, `login.html`, `mfa.html`, `products.html`, `run_status.html`.
- `management/commands/seed_portal_brands.py` — makes both brands login-ready.

Wiring (existing files, minimal edits):

- `pulse/settings/*`: add `apps.brand_portal_ui` to `INSTALLED_APPS`.
- `pulse/urls.py`: add `path("portal/", include("apps.brand_portal_ui.web_urls"))`.

Extracted shared interface:

- `apps/ai_service/services.py::stage_and_enqueue_batch(brand_account, items) -> IngestionRun`
  - Creates `IngestionRun(trigger_source=TRIGGER_BATCH_API, status=PENDING)`, uploads input JSON to `catalog-ingestion/batch-input/{brand}/{run}.json` via `connection.get_bucket()`, enqueues `batch_embed_and_ingest.delay(run_id, items_gcs_ref)`, sets `task_id`; raises on storage failure (mapped to 502 by the API view).
  - `BatchEmbedIngestAPIView.post` refactored to call this; **no behavioral change** to the API response.

## Data Models

No new models and no migrations.

Reused: `apps.ai_service.models.IngestionRun` (fields: `id`, `brand_account`, `status`, `run_type`, `trigger_source`, `extracted_count`, `embedded_count`, `upserted_count`, `removed_count`, `error_count`, `error_detail`, `task_id`, `staging_uri`, timestamps). The portal reads it for status; the shared service creates it.

Transient batch item shape (not persisted as a model):
- `id` = `f"{brand_account.id}:{external_key}"`.
- `text` = newline-joined `name`, `description`, `category_path`, then `k: v` attribute lines.
- `metadata` = `{brand_uuid, category_top, category_path, in_stock, external_key}`.

## Celery Tasks

No new tasks. Reuses `apps.ai_service.tasks.batch_embed_and_ingest` unchanged: embeds items, shards to JSONL, uploads shards to GCS. It does not push to the Vertex index (batch path stops at GCS staging).

## RAG / AI Changes

None to embedding or vector logic. The adapter emits exactly the item contract the pipeline already consumes; the existing `BatchEmbedRequestSerializer` enforces required fields (`id`, `text`) and the 5000-item cap before the service runs.

## Error Handling

- **Vector store unavailable**: portal calls `vector_store_available()` (or catches the service raising the same condition) and renders the honest `unavailable_reason` on the products page — mirrors the API 503, no false success.
- **GCS staging failure**: `stage_and_enqueue_batch` marks the run `FAILED` with `error_detail` and raises; the API view maps to 502, the portal renders the failure on `run_status.html`.
- **Auth failures**: invalid credentials -> re-render login with error; expired/invalid `mfa_token` or wrong TOTP -> re-render MFA with error; MFA rate-limit honored by `TOTPService`.
- **Session missing/expired**: portal views redirect to `/portal/login/`.
- **Form validation**: empty required fields or malformed attributes -> field errors re-rendered; nothing enqueued.
- **Onboarding gate**: if a brand is not gate-clean, the underlying flow returns the gate response; the seed command prevents this for the two sandbox brands.

## Permissions & Auth

- Reuses credential auth + `TOTPService` + `PulseTokenObtainSerializer`. Brand/admin MFA is honored exactly as the API enforces it.
- Django session holds `access_token` + `brand_account_id` post-MFA; portal views require both.
- Ingestion is called server-side with the session-resolved `brand_account`; the form can never set brand context.
- Standard Django CSRF on all POST forms.
- Seeded brands are made gate-clean so `OnboardingGateMiddleware` passes; no middleware change.

## Correctness Properties

### Property 1: Brand isolation
**Validates: Requirements 5.1, 9.1**

For any session bound to brand A, every created `IngestionRun` has `brand_account == A`, and the products/runs list shows only brand A runs. A form value claiming brand B has no effect.

### Property 2: Single ingestion path
**Validates: Requirements 4.1**

Portal and API produce runs via the same `stage_and_enqueue_batch`; there is exactly one staging+enqueue implementation.

### Property 3: Honest availability
**Validates: Requirements 7.1**

Submit succeeds (202-equivalent redirect) only when `vector_store_available()` is true; otherwise the user sees the real unavailable reason.

### Property 4: Idempotent id shape
**Validates: Requirements 4.1, 6.1**

Re-submitting the same `external_key` for the same brand yields the same item `id`, so re-ingestion overwrites rather than duplicates downstream.

### Property 5: No token leak
**Validates: Requirements 1.1, 8.1**

Session tokens are not rendered in templates; TOTP secrets/passwords appear only in the sandbox seed command output.

## Testing Strategy

- Adapter unit test: rows -> correct `{id,text,metadata}`; brand-prefixed id; passes `BatchEmbedRequestSerializer`.
- View tests (Django test client): unauthenticated `/portal/products/` redirects to login; login->MFA->products happy path (TOTP/JWT mocked as needed); ingestion service mocked to assert it is called with the session brand_account and never a form-supplied brand.
- Service test: `stage_and_enqueue_batch` with GCS bucket and `batch_embed_and_ingest.delay` mocked; asserts `IngestionRun` created with `TRIGGER_BATCH_API` and the input blob path; 502/FAILED path on upload error.
- Cross-brand isolation test: brand A session cannot create a brand B run; runs list scoped to session brand.
- Regression: existing `ai_service` batch API tests still pass after the service extraction (no behavior change).

## Risks / Notes

- Only one behavioral touch to existing app code: extracting `stage_and_enqueue_batch` (pure refactor, avoids a parallel ingestion path).
- `pulse/urls.py` + `INSTALLED_APPS` are danger-zone; edits limited to one include line and one app entry.
- Printing TOTP secrets/passwords is acceptable only for these seeded sandbox brands; the command documents this.
- Requires GCS/Vertex available or the portal surfaces the honest 503 reason, same as the API.

---
Please review. Reply with approval (or changes). I will not proceed to tasks until you approve.





