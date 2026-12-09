# Requirements: Brand Product Entry & GCS Ingestion UI

**Spec ID:** brand-product-ingestion-ui
**Date:** 2026-08-31
**Status:** Draft

## Summary

Provide a minimal Django server-rendered (template) web UI, mounted inside `pulse-api`, that lets a brand owner log in, land on a "Products" tab, enter one or more products via a form, and submit them to be embedded and staged into GCS via the existing `ai_service` batch ingestion pipeline. The UI is a sandbox/testing tool for two seeded brands (BrewHaus, Daily Grind) so their catalog data can be embedded end-to-end without Postman. It reuses the existing batch endpoint contract and the existing GCP/Vertex/GCS wiring — it does not introduce a new ingestion path.

## Affected Apps

- **identity** — brand-owner authentication (login + mandatory MFA), user/brand seeding. No API contract changes; UI consumes existing endpoints/services.
- **ai_service** — existing `BatchEmbedIngestAPIView` + `batch_embed_and_ingest` Celery task + `connection.get_bucket()` / `vector_store_available()`. Consumed as-is.
- **core** — `OnboardingGateMiddleware` (must be satisfied for the two brands), request/brand context. No changes expected.
- A **new** thin web layer (templates + template views + web URLs). Proposed home: a small module in `apps/ai_service` (web views/templates) OR a dedicated `apps/brand_portal_ui` app — to be decided in design.

## User Stories

- As a **brand owner**, I want to log in through a web page (email + password + MFA code), so that I get an authenticated brand-scoped session in the browser.
- As a **brand owner**, I want a "Products" tab with a form to enter product details (name, description, category, SKU/external key, in-stock, attributes), so that I can add my catalog without using Postman.
- As a **brand owner**, I want to submit the entered products and have them embedded and staged into GCS, so that my brand's catalog embeddings exist in the vector-store staging bucket.
- As a **brand owner**, I want to see the resulting ingestion run id and its status (pending → running → succeeded/failed) after submitting, so that I can confirm the embeddings were written to GCS.
- As a **tester**, I want the two seeded brands (BrewHaus, Daily Grind) to be fully login-ready (password set, MFA enrolled, onboarding gates satisfied), so that I can exercise the flow immediately.

## Acceptance Criteria

- [ ] A web login page exists (server-rendered) that authenticates a brand owner and completes the MFA step, resulting in a usable authenticated browser session.
- [ ] After login, the brand owner sees a "Products" tab/page scoped to their own brand only (no cross-brand data).
- [ ] The Products page has a form to enter one or more products with at least: name, description, category path, external key (SKU), in-stock flag, and free-form attributes.
- [ ] Submitting the form transforms the entered products into the batch item contract (`{id, text, metadata}`) and drives the existing batch ingestion (embeds + stages JSONL into GCS). No new/parallel ingestion path is created.
- [ ] `brand_account` is always resolved server-side from the authenticated session — never accepted from the browser form.
- [ ] On submit, the UI shows the created ingestion run id and current status, and can refresh/poll the status.
- [ ] When the vector store is unavailable, the UI surfaces the honest reason (mirrors the API's 503 `detail`) instead of a false success.
- [ ] Both seeded brand owners can log in end-to-end: password set, MFA enrolled, `requires_password_reset` cleared, `onboarding_status=approved`, and outlets configured (so `OnboardingGateMiddleware` does not block them).
- [ ] The two brands' data stays isolated: BrewHaus submissions produce runs owned by BrewHaus, Daily Grind by Daily Grind.

## Scope

### In Scope

- Server-rendered Django templates + template views for: login (with MFA step), and a Products entry/list tab.
- A server-side adapter that maps submitted product rows to the existing batch item shape and invokes the existing batch ingestion flow.
- Displaying ingestion run id + status (via existing `IngestionRun` / runs endpoint or direct model read).
- Seeding both brands to a login-ready + gate-satisfied state (passwords, MFA enrollment, outlets, approval).
- Session-based authentication for the browser UI (how the browser holds the brand-scoped identity) — mechanism decided in design.

### Out of Scope

- Any change to the `ai_service` batch ingestion contract, embedding logic, GCS layout, or Vertex index behavior.
- Editing/deleting existing products, catalog CRUD persistence beyond what ingestion needs, or a full catalog model.
- New authentication backends or removing/altering MFA enforcement for real (production) users.
- CSV/file upload import (form entry only for this iteration).
- Consumer-facing UI, styling polish, or SPA/JS framework.
- Pushing to the Vertex index (the batch path intentionally stops at GCS staging).

## Dependencies

- Existing `ai_service` batch pipeline: `BatchEmbedIngestAPIView`, `batch_embed_and_ingest`, `connection.get_bucket()`, `vector_store_available()`.
- GCP/Vertex/GCS config already wired in `.env` (project `demand-first-commerce`, bucket `demand-first-commerce-rag`, index/endpoint IDs, `text-embedding-005`) and credential file in `keys/` (referenced by path only).
- `identity` auth flow: `LoginAPIView`, `MFAEnrollAPIView`, `MFAVerifyAPIView`, `BrandResetPasswordAPIView`, `OutletConfigureAPIView`.
- `core.OnboardingGateMiddleware` gates (password reset → approval → outlets configured).
- Two seeded brands: BrewHaus (`f5be3ebd-9dac-49f4-a6ab-5d4c6342e384`), Daily Grind (`c4f6dc58-6f32-47b1-a1e4-4e71d01852d6`).

## Open Questions (must resolve before design)

1. **Session mechanism for the browser UI.** Platform auth is JWT + mandatory MFA, delivered for API clients. A server-rendered UI needs to hold identity across requests. Options: (a) use Django's session login for these sandbox users in parallel with the existing JWT flow; (b) have the template views perform the JWT+MFA handshake server-side and stash tokens in the Django session, then attach them to internal calls. This affects how `request.brand_account` gets populated for ingestion (RBAC middleware reads JWT / `X-Brand-Account-ID`).
2. **MFA UX.** MFA is mandatory and not flag-bypassable. For the login page: a real TOTP step (enroll once, then enter code from an authenticator app), or seed-enroll MFA and have the page accept the current TOTP for that seeded secret?
3. **Where the web layer lives.** New `apps/brand_portal_ui` app vs. web views/templates under `apps/ai_service`. Preference?
4. **Products persistence.** Should entered products be saved to a model, or fire-and-forget into ingestion (form → batch items → GCS) with no local catalog table?

---
Please review. Reply with approval (or changes) and answer the 4 open questions so design can be grounded. I will not proceed to design until you approve.
