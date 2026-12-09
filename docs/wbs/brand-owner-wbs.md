# WBS — Brand Owner Role (Developer Detail)

**Role Code:** `brand_owner`
**Phase:** MVP (core), FF (enhancements), V2 (horizon)
**Note:** Owner is a strict superset of Admin + Staff. Solo operator must run everything at MVP.

---

## WP1: Onboarding & Identity

---

### 1.1 Sign Up & Create Brand Account (BO-ONB-01) — MVP

#### Task 1.1.1: Brand Registration API

**Description:** Create a REST endpoint for brand owners to self-register on the web portal, establishing the brand entity and owner identity.

**Subtasks:**
- Create `POST /api/v1/brands/register/` endpoint
- Accept: `brand_name`, `owner_email`, `password`
- Validate: email format, email uniqueness (brand name can duplicate)
- Create `Brand` entity (status=unverified) + `BrandUser` (role=owner, email_unconfirmed)
- Send verification email with confirmation link
- On email confirmation: set email_confirmed=true
- Return 201 with brand_id + user_id

**Acceptance Criteria:**
- [ ] Brand + owner user created in one flow
- [ ] Duplicate email rejected (409); duplicate brand name allowed
- [ ] Unverified brand: blocked from payouts and verified badge
- [ ] Email verification flow functional
- [ ] Onboarding checklist initiated at step 1 on signup
- [ ] Owner gets full permission superset from creation

---

### 1.2 Business Verification (BO-ONB-02) — MVP

#### Task 1.2.1: Verification Submission API

**Description:** Allow brand owner to submit business documents and identity data for KYC review.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/verification/submit/`
  - Accept: business_registration_doc (file), owner_id_doc (file), additional_docs (optional)
  - Validate: file types (PDF/JPEG/PNG), file sizes (max 10MB each)
  - Create `VerificationCase` with status=pending
  - Upload docs to secure storage (encrypted at rest)
  - Notify KYC Reviewer queue (role 24)
- Create `GET /api/v1/brands/{brand_id}/verification/status/` — check status
- On approval (by KYC Reviewer): brand.verified=true, badge issued, payouts unlockable

**Acceptance Criteria:**
- [ ] Documents uploaded and stored securely (encrypted at rest)
- [ ] Verification case created in pending state
- [ ] KYC Reviewer notified of new submission
- [ ] Status queryable by brand owner
- [ ] Approval unlocks payouts + grants badge (downstream from KYC Reviewer decision)
- [ ] Rejection provides reason + allows resubmission

---

### 1.3 Select Plan & Set Up Billing (BO-ONB-05) — MVP

#### Task 1.3.1: Plan Selection API

**Description:** Allow brand owner to choose a plan tier and set up subscription billing.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/plan/`
  - Body: `{ "plan": "basic"|"grow"|"advanced"|"plus", "payment_method_token": str (for paid plans) }`
  - Basic: no payment method required (free, transaction-fee-only)
  - Grow/Advanced/Plus: payment method required (Stripe subscription)
  - On selection: create Stripe subscription (if paid), apply feature entitlements immediately
  - Sending offers: ALWAYS free on every plan (no gating)
  - OfferAutomation: Grow+ only
- Create `PATCH /api/v1/brands/{brand_id}/plan/` — change plan (upgrade/downgrade)
  - Downgrade from Grow+ to Basic: deactivate automation rules
  - Prorate billing on change
- Create `GET /api/v1/brands/{brand_id}/plan/` — current plan + features

**Acceptance Criteria:**
- [ ] Basic plan activatable without payment method
- [ ] Paid plans require valid payment method (Stripe)
- [ ] Offer sending is free on ALL plans (hardcoded, not configurable)
- [ ] OfferAutomation gated to Grow+ (Basic gets 403 on automation endpoints)
- [ ] Downgrade deactivates automation rules
- [ ] Plan change applies feature entitlements immediately

---

### 1.4 Payout Account Setup (BO-ONB-06) — MVP

#### Task 1.4.1: Payout Account Registration

**Description:** Allow verified brand owners to register their payout destination (bank/wallet).

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/payout-account/`
  - Body: `{ "type": "bank"|"wallet", "account_number": str, "bank_name": str, "account_title": str }`
  - Validate: brand must be verified (BO-ONB-02 passed)
  - If not verified: return 403 "Complete business verification first"
  - Validate account details (basic format check)
  - Store securely (encrypted, PII-level protection)
  - Changing payout account: requires DUAL-CONTROL (BO-TEM-06 — two approvers)
- Create `GET /api/v1/brands/{brand_id}/payout-account/` — current payout method (masked)
- Owner-only endpoint (admin cannot access)

**Acceptance Criteria:**
- [ ] Only verified brands can set up payout accounts
- [ ] Account details stored encrypted
- [ ] Changing the payout account requires dual-control (two authorized approvers)
- [ ] Owner-only access (admin gets 403)
- [ ] GET returns masked account details (last 4 digits only)

---

### 1.5 Claim Stub Profile (BO-ONB-03) — MVP

#### Task 1.5.1: Stub Claim Initiation

**Description:** Allow an owner to claim a platform-seeded ghost/stub brand profile and go through verification to take ownership.

**Subtasks:**
- Create `POST /api/v1/brands/claim-stub/`
  - Body: `{ "stub_brand_id": str }`
  - Validate: stub exists, status is claimable, not already claimed
  - Create a `StubClaim` linking the user to the stub
  - Automatically create a `VerificationCase` for this claim
  - Notify KYC Reviewer queue (role 24)
- On verification approval (by KYC Reviewer):
  - Bind stub brand → claimant as owner
  - Preserve platform-computed data (reviews, demand signals, canonical-product links)
  - Block further claims on this stub
  - Set brand status → active, verified
- On verification rejection:
  - Claim rejected; stub remains claimable by others
  - Claimant notified with reason + can retry with better docs

**Acceptance Criteria:**
- [ ] Only one claim can succeed per stub (one owner per brand)
- [ ] Claiming requires passing full verification (same as BO-ONB-02)
- [ ] Platform-computed data (reviews, demand signals) survives intact through the claim
- [ ] Competing simultaneous claims: first to verify wins; others rejected
- [ ] Owner of claimed brand gets full permission superset
- [ ] Canonical product reviews on the stub remain aggregated correctly
- [ ] All claims and outcomes audit-logged

---

### 1.6 Guided Onboarding Checklist (BO-ONB-04) — MVP

#### Task 1.6.1: Onboarding Checklist Engine

**Description:** Track and surface the new brand's onboarding progress toward becoming operational.

**Subtasks:**
- Create `OnboardingChecklist` model:
  - `brand` (FK), `steps` (JSONField):
    - `email_verified` (bool), `plan_selected` (bool), `verification_submitted` (bool), `verification_approved` (bool)
    - `first_listing_created` (bool), `payout_account_set` (bool), `coverage_declared` (bool)
    - `first_offer_sent` (bool), `first_order_completed` (bool)
  - `completeness_score` (IntegerField 0-100, computed)
  - `updated_at`
- Computation: `completeness_score = (completed_steps / total_steps) * 100`
- Create `GET /api/v1/brands/{brand_id}/onboarding/checklist/`
  - Returns: all steps with completion status + next recommended step
  - Show step dependencies (e.g., payout requires verification first)
- Auto-update: on relevant events (listing created, verification approved, etc.), Celery signals update the checklist
- Completeness score is DISTINCT from reliability (never conflated)

**Acceptance Criteria:**
- [ ] Checklist tracks all onboarding milestones
- [ ] Steps show dependencies (can't set payout before verification)
- [ ] Auto-updates when milestones are completed (no manual checkbox)
- [ ] Completeness score computed and distinct from reliability
- [ ] Next recommended step surfaced
- [ ] Score persists (never goes backwards unless an action is explicitly reversed)

---

## WP2: Catalog & Matching

---

### 2.1 Hybrid Catalog by Vertical (BO-CAT-01) — MVP

#### Task 2.1.1: Seller Listing Model (Dual-Shape)

**Description:** Create the catalog model that supports both retail (canonical product) and food/services (brand-owned) shapes.

**Subtasks:**
- Create `SellerListing` model in `common/models.py`:
  - `brand` (FK), `branch` (FK, nullable for single-branch brands)
  - `listing_type` (CharField: retail_canonical / brand_owned)
  - `canonical_product` (FK, nullable — required for retail, null for food/services)
  - `title`, `description`, `specs` (JSONField), `condition` (new/used/any)
  - `price_cents` (IntegerField), `eta_minutes` (IntegerField)
  - `modes` (ArrayField of supported modes: delivery/pickup/food/service)
  - `coverage_area` (GeometryField or FK to CoverageArea)
  - `stock_status` (in_stock/out_of_stock), `is_active` (BooleanField)
  - `created_at`, `updated_at`, `is_deleted` (soft delete)
- Create `CanonicalProduct` model (for retail/electronics):
  - `sku`, `name`, `category`, `attributes` (JSONField)
  - Reviews aggregate at THIS level for retail
- Offer pre-fill: when creating an offer, pull from the matching SellerListing directly
- NO separate offer-template system (catalog IS the template)

**Acceptance Criteria:**
- [ ] Retail listings require canonical_product FK; food/services do not
- [ ] Both shapes support: title, description, specs, price, ETA, modes, coverage
- [ ] Reviews aggregate at canonical_product for retail; at SellerListing for food/services
- [ ] Offers pre-fill from the listing (no separate template store)
- [ ] Out-of-stock listings excluded from matching
- [ ] Soft-delete preserves history; hard-delete only by GDPR process

---

### 2.2 Signal-Matching Engine (BO-CAT-02) — MVP

#### Task 2.2.1: Exact-Match Routing Service

**Description:** Build the service that routes consumer signals to brands based on exact catalog matches.

**Subtasks:**
- Create `MatchingService` in `common/services/matching.py`
- Input: a Signal (item, spec, condition, mode, area)
- Query `SellerListing` for brands matching ALL dimensions:
  - Item/category: text/category match between signal item and listing title/category
  - Spec: key-value match on structured spec fields
  - Condition: listing condition matches signal condition (or listing=any)
  - Mode: listing.modes contains signal.mode
  - Area: listing.coverage_area intersects signal.area (PostGIS ST_Intersects)
  - Stock: listing.stock_status = in_stock
  - Active: listing.is_active = true
- Exclude: brands blocked by this consumer
- Exclude: brands that are closed (outside business hours)
- Create `SignalMatch` for each qualifying brand
- Audit-log the routing decision with config snapshot (ENG-07 diagnostic)
- Record config snapshot for appeal path (stock, hours, capacity at routing time)

**Acceptance Criteria:**
- [ ] Only exact-matching listings produce a SignalMatch (no fuzzy/partial routing)
- [ ] Out-of-stock, inactive, and closed-hours listings excluded
- [ ] Blocked brands excluded
- [ ] No broadcast mechanism (every match traces to a real catalog entry)
- [ ] Config snapshot stored for whyDidIMatch diagnostic
- [ ] Signal with zero matches: created successfully (waits for future matches or expires)

---

### 2.3 Bulk Import / Sync (BO-CAT-03) — MVP

#### Task 2.3.1: Catalog Bulk Import API

**Description:** Allow brands to upload a CSV/file to create multiple seller_listings at once, or sync from an external source.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/catalog/import/`
  - Accept: CSV file (multipart upload)
  - CSV columns: title, description, category, specs_json, condition, price_cents, eta_minutes, modes, stock_status
  - For retail: `canonical_product_sku` column (maps to existing CanonicalProduct by SKU)
  - For food/services: no SKU required (creates brand-owned items)
- Processing (Celery async task `import_catalog_bulk`):
  - Validate each row against schema
  - For retail rows: look up CanonicalProduct by SKU; if not found → flag row as "unmapped"
  - For valid rows: create SellerListing records
  - For invalid rows: collect errors (row number + reason)
  - Return import result: `{ "imported": N, "failed": M, "unmapped": K, "errors": [...] }`
- Create `GET /api/v1/brands/{brand_id}/catalog/import/{job_id}/status/` — poll progress
- Rate limit: max 1 concurrent import per brand

**Acceptance Criteria:**
- [ ] CSV upload creates seller_listings for valid rows
- [ ] Invalid rows reported with specific error per row (not silent failure)
- [ ] Unmapped SKUs flagged separately (not rejected entirely)
- [ ] Async processing with progress polling
- [ ] Max 1 concurrent import per brand (409 if already running)
- [ ] 10,000-row import completes in < 5 minutes
- [ ] Duplicate prevention: same SKU + brand = update existing listing (not create duplicate)

---

### 2.4 Inventory/Stock Management (BO-CAT-04) — MVP

#### Task 2.4.1: Stock Status Management API

**Description:** Allow owner to toggle stock status per listing, immediately affecting signal matching.

**Subtasks:**
- Create `PATCH /api/v1/brands/{brand_id}/catalog/{listing_id}/stock/`
  - Body: `{ "stock_status": "in_stock"|"out_of_stock" }`
  - On out_of_stock: immediately exclude from MatchingService queries
  - On in_stock: resume eligibility for matching
  - Takes effect within 1 second (cache invalidation)
- Bulk stock update: `PATCH /api/v1/brands/{brand_id}/catalog/stock/bulk/`
  - Body: `{ "listing_ids": [...], "stock_status": "out_of_stock" }`
  - For end-of-day scenarios (close all items)
- Audit: stock changes logged with actor + timestamp

**Acceptance Criteria:**
- [ ] Out-of-stock listings excluded from ALL matching immediately (< 1 second)
- [ ] In-stock change resumes matching immediately
- [ ] Automation blocked for out-of-stock items (guardrail check)
- [ ] Bulk update available for multiple listings at once
- [ ] Stock changes audited

---

### 2.5 Catalog Gap Prompts (BO-CAT-05) — FF

#### Task 2.5.1: Demand-Gap Alert System

**Description:** Surface prompts when unmatched consumer demand exists near the brand's category/area that they could serve.

**Subtasks:**
- Create Celery periodic task `compute_catalog_gaps(brand_id)` (daily):
  - Query signals in the brand's area with zero or low match count
  - Filter to categories adjacent to brand's existing catalog
  - Compute: `{ "category": str, "signal_count": int, "avg_price_expectation": float }`
  - Only include categories with >= 5 unique consumers (k-anonymity)
- Create `GET /api/v1/brands/{brand_id}/analytics/catalog-gaps/`
  - Returns ranked gap list (highest demand first)
- Frontend: optional prompt card on dashboard ("23 people want X in your area — add it to your catalog")
- Prompts NEVER auto-modify catalog (information only)

**Acceptance Criteria:**
- [ ] Gaps identified from real demand data (not fabricated)
- [ ] Only adjacent categories shown (not random verticals)
- [ ] k-anonymity: segments with < 5 consumers suppressed
- [ ] Prompts never auto-create listings (owner decides)
- [ ] No individual buyer PII in gap data
- [ ] Updated daily (not real-time)

---

## WP3: Signal Inbox & Response Duty

---

### 3.1 Owner Signal Inbox (BO-SIG-01) — MVP

#### Task 3.1.1: Real-Time Signal Inbox API

**Description:** Create the signal inbox showing all matched signals across all branches in real-time.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/signals/inbox/`
  - Query: `SignalMatch.objects.filter(brand=brand, signal__status='waiting')`
  - Returns per signal: item, spec, condition, mode, area, urgency_tier, time_remaining, matched_listing_id
  - Sort: urgency first, then time_remaining (most urgent + oldest first)
  - EXCLUDE: buyer reputation, buyer identity, buyer order count (NEVER visible)
  - Paginated: cursor-based, 20 per page
- WebSocket channel `brand_signals.{brand_id}` for real-time new arrivals + expirations
- When signal expires or fulfils: push removal event to WebSocket

**Acceptance Criteria:**
- [ ] Only exact-matched, active signals appear
- [ ] Buyer reputation NEVER visible
- [ ] New signals appear within 3 seconds via WebSocket
- [ ] Expired/fulfilled signals removed in real-time
- [ ] Owner sees ALL branches (not scoped like staff)
- [ ] Paginated correctly

---

### 3.2 Send Offer (BO-SIG-02) — MVP

#### Task 3.2.1: Offer Creation from Signal Inbox

**Description:** Allow owner to send an offer against a matched signal, pre-filled from the matching catalog listing.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/offers/`
  - Body: `{ "signal_match_id": str, "listing_id": str, "price_cents": int (optional), "eta_minutes": int (optional), "terms": str (optional) }`
  - If optional fields omitted: pre-fill from the matched SellerListing
  - Validate:
    - Signal match exists and signal is still active (not expired/cancelled/fulfilled)
    - Listing is active and in-stock
    - One active offer per brand per signal (duplicate blocked)
    - Price >= price_floor if configured
  - Create `Offer` record: status=active, linked to signal + listing + brand
  - Record `offer_sent_at` timestamp (feeds responsiveness metrics)
  - Push offer to consumer via WebSocket
  - Sending is FREE at any volume (never charged, no cap)
- Return 201 with offer object

**Acceptance Criteria:**
- [ ] Offer pre-fills from listing when optional fields omitted
- [ ] Expired signal returns 410
- [ ] Out-of-stock listing returns 409
- [ ] Duplicate offer on same signal returns 409
- [ ] Sending is FREE (no charge, no volume cap)
- [ ] offer_sent_at recorded for responsiveness metric
- [ ] Consumer receives offer in real-time

---

### 3.3 Response Duty & Decline Tracking (BO-SIG-03) — MVP

#### Task 3.1.1: Response Rate Computation

**Description:** Track every signal match resolution and compute the brand's signal-response rate as a first-class reliability metric.

**Subtasks:**
- Fields on `SignalMatch`: `response_type` (offer_sent/declined_with_reason/non_response), `decline_reason_code`, `responded_at`
- Computation (Celery periodic, hourly):
  - `signal_response_rate = (offer_sent + declined) / total_matched_signals` (rolling 90 days)
  - `decline_rate = declined / total_matched` (by reason breakdown)
  - `non_response_rate = non_response / total_matched`
- Non-response recorded automatically when signal expires without a response from this brand
- Response rate feeds reliability computation (as a component)
- NEVER impacts buyer standing

**Acceptance Criteria:**
- [ ] Every signal match resolves to one of three states (offer_sent/declined/non_response)
- [ ] Metrics computed rolling 90 days, updated hourly
- [ ] Non-response auto-recorded on signal expiry
- [ ] Response rate feeds into reliability score as a component
- [ ] Buyer standing NEVER affected by brand non-response
- [ ] Decline rate visible with reason breakdown

---

## WP4: Offer Automation

---

### 4.1 OfferAutomation Rules (BO-AUT-01) — MVP

#### Task 4.1.1: Automation Rule CRUD

**Description:** Allow owners on Grow+ to create automation rules that auto-send offers on qualifying matches.

**Subtasks:**
- Create `AutomationRule` model:
  - `brand` (FK), `name`, `is_enabled` (BooleanField)
  - `match_criteria` (JSONField: category, mode, area filters)
  - `timing` (CharField: instant/delayed/business_hours_only)
  - `delay_seconds` (IntegerField, nullable)
  - `guardrails` (JSONField: price_floor, price_ceiling, margin_min, coverage_area_ids, time_windows)
  - `created_at`, `updated_at`
- Create `POST /api/v1/brands/{brand_id}/automation/rules/`
  - Plan check: brand must be on Grow/Advanced/Plus
  - If Basic: return 403 "Upgrade to Grow+ for automation"
- Execution flow (triggered by MatchingService):
  1. Signal matches a listing → check if automation rule covers this match
  2. Evaluate ALL guardrails at send time (not just at rule creation)
  3. If all pass: auto-send offer pre-filled from listing
  4. If any guardrail fails: route to manual inbox (not silently dropped)
- On plan downgrade to Basic: set all rules to is_enabled=false

**Acceptance Criteria:**
- [ ] Rules only creatable on Grow+ plans (Basic blocked)
- [ ] Auto-offers fire only on real catalog matches + all guardrails passing
- [ ] Guardrails re-evaluated at SEND time (not just creation)
- [ ] Failed guardrail: signal falls back to manual inbox (never dropped)
- [ ] Plan downgrade disables all automation rules
- [ ] Automation competes on SPEED only (never overrides best-match ranking)
- [ ] Catalog listing is source of truth for offer (no separate template)

---

## WP5: Team & Multi-Location

---

### 5.1 Dual-Control System (BO-TEM-06) — MVP

#### Task 5.1.1: Dual-Control Enforcement

**Description:** Require two authorized parties for payout-account changes and above-threshold refunds.

**Subtasks:**
- Create `DualControlRequest` model:
  - `action_type` (payout_account_change/refund_above_threshold)
  - `initiator` (FK user), `approver_1` (FK user, nullable), `approver_2` (FK user, nullable)
  - `payload` (JSONField: the action details), `threshold_at_initiation` (for refunds)
  - `status` (pending/approved/rejected/expired), `expires_at` (validity window)
  - `created_at`, `approved_at`
- Flow:
  1. Initiator triggers the action → system creates DualControlRequest
  2. System notifies authorized approvers (owner + any brand_owner_delegate)
  3. First approver signs off → `approver_1` set (cannot be initiator)
  4. If action requires TWO approvers (e.g., payout change): wait for second
  5. On fully approved: execute the action
  6. On expiry (48h default): expire without executing
- Validations:
  - Initiator CANNOT be an approver (self-approval blocked)
  - Approver must hold the required attribute (refund/payout)
  - For refunds: cumulative check (multiple partials crossing threshold)

**Acceptance Criteria:**
- [ ] Payout-account change always requires two approvers
- [ ] Above-threshold refunds require two approvers
- [ ] Initiator cannot self-approve (structurally blocked)
- [ ] Pending requests visible to authorized principals
- [ ] Expired requests never execute (auto-expire after 48h)
- [ ] Cumulative partial refunds crossing threshold trigger dual-control
- [ ] Sole owner with no admin: payout change CANNOT complete (friction is intentional)
- [ ] All initiations, approvals, rejections, and expirations audit-logged

---

### 5.2 Owner Delegate Attribute (BO-TEM-05) — MVP

#### Task 5.2.1: Brand Owner Delegate Grant/Revoke

**Description:** Allow the owner to temporarily grant full owner-level authority to an admin.

**Subtasks:**
- Create `DelegateGrant` model:
  - `brand` (FK), `grantee` (FK — must be brand_admin role), `granted_by` (FK — must be owner)
  - `granted_at`, `expires_at` (nullable for indefinite), `revoked_at` (nullable)
  - `status` (active/expired/revoked)
- Create `POST /api/v1/brands/{brand_id}/delegates/grant/`
  - Body: `{ "admin_user_id": str, "expires_at": datetime|null }`
  - Validate: grantee holds brand_admin role (not staff — staff must be promoted first)
  - On grant: elevate grantee's effective ceiling to owner level (billing + payout)
- Create `POST /api/v1/brands/{brand_id}/delegates/{grant_id}/revoke/` — one-tap revocation
  - Immediate effect on next request
- Auto-expire: Celery task revokes at expires_at
- Constraints:
  - Delegate cannot grant delegation onward
  - Delegate cannot remove or demote the owner
  - Delegate cannot self-approve dual-control (still needs two parties)
  - Every grant and every privileged USE is audit-logged

**Acceptance Criteria:**
- [ ] Only owner can grant delegation
- [ ] Only brand_admin can receive it (staff must be promoted first)
- [ ] Delegate gets owner-level access (billing + payout)
- [ ] One-tap revocation by owner (immediate)
- [ ] Auto-expires if time-boxed
- [ ] Cannot grant onward or remove the owner
- [ ] Dual-control still required (delegate cannot self-approve)
- [ ] Named `brand_owner_delegate` (never "super admin" — avoids collision with platform role)
- [ ] Every grant and privileged use audit-logged

---

## WP6: Billing & Payouts

---

### 6.1 Transparent Billing (BO-BIL-01) — MVP

#### Task 6.1.1: Billing Dashboard API

**Description:** Provide clear breakdown of subscription + transaction fees.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/billing/`
  - Returns: current plan, monthly subscription cost (0 for Basic), transaction fee %, current period usage
  - Per-order: fee amount deducted
  - Explicit statement: "Sending offers is always free"
  - Invoice history: list of past invoices with download links
- Create `GET /api/v1/brands/{brand_id}/billing/invoices/{invoice_id}/download/`
- Owner-only endpoint (admin gets 403 on billing surfaces)

**Acceptance Criteria:**
- [ ] Shows plan + subscription + transaction fee clearly
- [ ] Offer sending explicitly noted as free
- [ ] Per-order fee visible
- [ ] Invoice download available
- [ ] Owner-only access (admin blocked)
- [ ] Fee percentage matches configured tier (inversely tiered ~2.5-5%)

---

## WP7: Analytics & Demand Intelligence

---

### 7.1 Reliability Dashboard (BO-ANA-03) — MVP

#### Task 7.1.1: Brand Reliability API

**Description:** Expose the brand's platform-computed reliability score with components and improvement guidance.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/analytics/reliability/`
  - Returns: overall_score (0-100), tier (highly_reliable/reliable/new), components breakdown, recency_window (90d), improvement_guidance
  - Components: fulfilled_rate, on_time_rate, as_described_rate, offer_honor_rate, signal_response_rate, inverse_dispute_rate
  - Improvement guidance: specific suggestions tied to lowest components
- Platform-computed, read-only (owner CANNOT edit)
- Signal_response_rate and decline_rate are MVP reliability metrics

**Acceptance Criteria:**
- [ ] Score computed platform-side, recency-weighted 90 days
- [ ] Tier boundaries: 95%+ highly_reliable, 85%+ reliable, else new
- [ ] Components individually visible
- [ ] Improvement guidance actionable ("Your on-time rate is 78% — focus on accurate ETAs")
- [ ] Owner cannot edit any value (read-only)
- [ ] Signal_response_rate is a first-class component (MVP, not FF)

---

### 7.2 Demand Intelligence (BO-ANA-04) — MVP

#### Task 7.2.1: Aggregate Demand Insights API

**Description:** Show aggregate demand in the brand's category/area — volume, trends, peak times.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/analytics/demand/`
  - Params: `period` (7d/30d/90d), `category` (optional filter)
  - Returns: signal_volume, trend (growing/stable/declining), peak_hours, mode_distribution
  - Data: aggregated from signals in brand's category/area
  - k-anonymity: suppress if < 5 unique consumers in a segment
  - NEVER exposes individual buyer PII
- Create `GET /api/v1/brands/{brand_id}/analytics/unmet-demand/`
  - Returns: categories with demand but no brand listings, ranked by volume
  - Feeds catalog gap prompts (BO-CAT-05)

**Acceptance Criteria:**
- [ ] Shows aggregate demand trends in brand's area
- [ ] Peak hours and mode distribution visible
- [ ] Unmet demand identifies catalog gaps
- [ ] k-anonymity: small segments suppressed
- [ ] No individual buyer PII ever exposed
- [ ] Platform-computed, distinct from brand-supplied data

---

## WP15: Integrations

---

### 15.1 Shopify Catalog Sync (BO-INT-01) — MVP

#### Task 8.1.1: Shopify Integration Service

**Description:** Connect Shopify so products map to seller_listings and stock stays synchronized.

**Subtasks:**
- Create `ShopifyIntegration` model: `brand` (FK), `shop_url`, `access_token` (encrypted), `sync_status`, `last_synced_at`
- Create `POST /api/v1/brands/{brand_id}/integrations/shopify/connect/` — OAuth flow
- Create Celery task `sync_shopify_catalog(brand_id)`:
  - Fetch products from Shopify API
  - Map to SellerListings: attach to canonical products where SKU matches
  - If no canonical product exists: create-and-link (or flag for review)
  - Sync stock status: Shopify inventory → listing.stock_status
  - Handle: rate limits (backoff), partial failures (valid items synced, failures reported)
- Schedule: every 1 hour (delta sync based on updated_at)
- Run async; report progress/completion to owner

**Acceptance Criteria:**
- [ ] Shopify products mapped to seller_listings on canonical products
- [ ] Stock status synchronized (out-of-stock in Shopify → excluded from matching)
- [ ] Rate limit handling (exponential backoff, no crash)
- [ ] Partial failures: valid rows imported, failures reported with reasons
- [ ] Async execution with progress reporting
- [ ] Delta sync (only changed products each run)
- [ ] Catalog remains source of truth for offer pre-fill

---

### 15.2 POS Integration (BO-INT-02) — MVP

#### Task 15.2.1: POS Stock Sync Service

**Description:** Integrate with Point-of-Sale systems to keep stock status synchronized between physical sales and Pulse.

**Subtasks:**
- Create `POSIntegration` model: `brand` (FK), `pos_type` (square/lightspeed/clover/custom), `credentials` (encrypted), `sync_status`, `last_synced_at`
- Create webhook receiver: `POST /api/v1/brands/{brand_id}/integrations/pos/webhook/`
  - Accept stock-change events from POS system
  - On stock-depletion event: update SellerListing.stock_status = out_of_stock
  - On stock-replenishment: update to in_stock
- Validate webhook signatures (prevent spoofed events)
- Fallback: polling-based sync every 30 minutes for POS systems without webhooks
- Map POS item IDs to SellerListing IDs (mapping table)

**Acceptance Criteria:**
- [ ] Stock changes in POS reflected in Pulse within 1 minute (webhook) or 30 minutes (poll)
- [ ] Webhook signature validation prevents unauthorized updates
- [ ] POS → Pulse mapping maintained per brand
- [ ] Failed mapping: logged for manual resolution (not silent)
- [ ] Integration status/health visible to owner

---

### 15.3 Inventory Sync (BO-INT-03) — MVP

#### Task 15.3.1: Inventory Quantity Tracking

**Description:** Track inventory quantities (not just in/out) for brands that need quantity-based stock management.

**Subtasks:**
- Add `quantity_available` (IntegerField, nullable) to `SellerListing`
- If quantity_available is tracked:
  - On offer accept: decrement quantity_available
  - When quantity_available reaches 0: auto-set stock_status = out_of_stock
  - On order cancel/refund: increment quantity_available
- If quantity_available is NULL: stock_status managed manually (toggle only)
- Sync from Shopify/POS: map inventory quantities when integration provides them

**Acceptance Criteria:**
- [ ] Quantity decrements on order creation
- [ ] Auto-out-of-stock when quantity hits 0
- [ ] Cancel/refund restores quantity
- [ ] Brands without quantity tracking use manual toggle (existing flow)
- [ ] Race condition: concurrent orders don't double-sell (DB-level atomic decrement)

---

## WP16: Trust & Compliance

---

### 16.1 Anti-Spam Acknowledgement (BO-TRU-01) — MVP

#### Task 16.1.1: Exact-Match Policy Enforcement

**Description:** Ensure the brand owner understands and operates within the exact-match signal routing model — no broadcast/blast mechanism exists.

**Subtasks:**
- On first login after signup: display exact-match policy acknowledgement screen
  - Content: "Signals reach your brand only when your catalog exactly matches. There is no broadcast or blast mechanism."
  - Owner must acknowledge (checkbox + confirm button)
  - Record acknowledgement in `BrandAuditLog`
- No API endpoint exists for broadcasting to all consumers
- No "promote" or "boost" mechanism exists (signals are purely demand-driven)
- Offer sending is always free (eliminates economic incentive to spam)
- Coverage indicator on dashboard: "Your catalog covers X of Y active categories in your area"

**Acceptance Criteria:**
- [ ] Owner acknowledges exact-match policy on first login
- [ ] No broadcast/blast/promote API exists anywhere in the system
- [ ] Offer creation validates that the signal was genuinely matched to this brand
- [ ] Coverage indicator helps owner understand their reach
- [ ] Acknowledgement audited; cannot be un-acknowledged

---

### 16.2 Immutable Audit Log (BO-TRU-02) — MVP

#### Task 9.1.1: Brand-Level Audit Log

**Description:** Record all sensitive brand-side actions in an append-only, retained audit log.

**Subtasks:**
- Create `BrandAuditLog` model (or use shared `AuditLog` with brand scope):
  - `brand` (FK), `actor` (FK user), `action` (CharField)
  - `target_type`, `target_id`, `before_value` (JSONField), `after_value` (JSONField)
  - `timestamp`, `ip_address` (nullable)
- Actions logged:
  - Team: invite, suspend, revoke, reassign, delegate grant/revoke
  - Plan/payout: plan change, payout account change (dual-control events)
  - Catalog: listing create/edit/delete
  - Automation: rule create/edit/enable/disable
  - Order: overrides, cancellation approvals
- Append-only: no UPDATE/DELETE on this table (DB permission)
- Owner can view: `GET /api/v1/brands/{brand_id}/audit-log/` (filterable by actor, action, date)
- Cannot edit or delete entries (no mutation endpoint)

**Acceptance Criteria:**
- [ ] All sensitive actions produce audit entries with actor + before/after
- [ ] Append-only (no edits/deletes by any brand-side role)
- [ ] Owner can view and filter the log
- [ ] Revoked members' past actions remain in the log
- [ ] Financial actions (plan/payout changes) audited distinctly
- [ ] No raw buyer PII in audit entries


---

## WP10: Order Management

---

### 10.1 Full Order Lifecycle (BO-ORD-01) — MVP

#### Task 10.1.1: Order State Machine

**Description:** Implement the full order lifecycle that varies by fulfilment mode, with mode-specific escrow release logic.

**Subtasks:**
- Create `Order` model:
  - `consumer` (FK), `brand` (FK), `branch` (FK, nullable), `offer` (FK), `signal` (FK)
  - `mode` (delivery/pickup/food/dine_in/service)
  - `status` (confirmed/preparing/ready/shipped/collected/completed/cancelled/failed)
  - `escrow_status` (held/released/refunded), `escrow_amount_cents` (IntegerField)
  - `delivery_confirmed_by` (CharField: consumer/rider/third_party/backstop, nullable)
  - `created_at`, `updated_at`, `completed_at`
- Mode-specific lifecycle:
  - **Food**: confirmed → preparing → ready → completed (escrow releases on completion)
  - **Pickup**: confirmed → preparing → ready → collected (escrow releases on collection-code scan)
  - **Delivery**: confirmed → preparing → shipped → completed (escrow releases via four-tier hierarchy)
  - **Dine-in**: confirmed → arrived → tab_open → closing → completed (escrow = capture at close)
  - **Services**: confirmed → in_progress → completed (escrow releases ~24h after completion)
- Escrow release logic per mode:
  - Food/pickup/services: brand can trigger completion → release
  - Delivery: brand CANNOT self-release. Must be: consumer confirm (Tier 1) > rider code (Tier 2) > backstop (Tier 4)
  - Dine-in: capture at tab close minus flagged items
- Consumer notification on every status advancement (real-time push)
- WebSocket: `brand_orders.{brand_id}` for new order arrivals

**Acceptance Criteria:**
- [ ] Each mode has its own valid state transitions (invalid transitions blocked)
- [ ] Escrow charged on order creation (or pre-authorized for dine-in)
- [ ] Delivery mode: brand CANNOT trigger escrow release (four-tier hierarchy enforced)
- [ ] Food/pickup mode: brand CAN trigger release via completion/code-scan
- [ ] Consumer notified on every status change
- [ ] Order creation notified to brand via WebSocket
- [ ] delivery_confirmed_by records exactly which tier released

---

### 10.2 Seller No-Show / Fail-to-Fulfil (BO-ORD-02) — MVP

#### Task 10.2.1: Seller Failure Detection & Auto-Refund

**Description:** Detect when a brand fails to fulfil within the fulfilment window and auto-refund the buyer.

**Subtasks:**
- Create Celery periodic task `detect_seller_failures` (every 15 minutes):
  - Query orders where: created_at + mode_fulfilment_window passed, status NOT in terminal states, no delivery/completion event
  - For each: set order status = `failed`
  - Auto-refund buyer to original payment method (via Finance escrow engine)
  - Record reliability event (negative, recency-weighted against the brand)
  - Notify buyer: "Your order was cancelled — refund on its way"
  - Notify brand: "Order #{id} marked as unfulfilled"
- Attribution:
  - Buyer no-show on pickup: NOT seller failure (separate flow)
  - Courier failure: NOT seller failure (flag for review, platform-side)
- Reliability penalty: recency-weighted, recorded in reliability score computation
- Penalty is NOT self-reversible by the brand (appeal via Support → Fraud/T&S investigation)

**Acceptance Criteria:**
- [ ] Seller no-show detected automatically when fulfilment window passes
- [ ] Buyer auto-refunded; no escrow to brand
- [ ] Reliability penalty recorded (feeds BO-ANA-03 score, recency-weighted ~90d)
- [ ] Buyer standing NEVER impacted
- [ ] Penalty not self-reversible (requires investigation for reversal)
- [ ] Buyer pickup no-show distinguished from seller failure
- [ ] Courier failure distinguished from seller failure
- [ ] Idempotent (running twice on same order doesn't double-penalty or double-refund)

---

## WP11: Profile & Storefront

---

### 11.1 Edit Brand Profile (BO-PRO-01) — MVP

#### Task 11.1.1: Brand Profile Management API

**Description:** CRUD for the brand's public-facing profile: cover image, logo, gallery, description, tags.

**Subtasks:**
- Create `PATCH /api/v1/brands/{brand_id}/profile/`
  - Editable fields: cover_image_url, logo_url, gallery (array of image URLs, max 10), description (max 2000 chars), tags (array of strings, max 20)
  - File upload: `POST /api/v1/brands/{brand_id}/profile/upload/` — upload image → CDN URL
    - Validate: JPEG/PNG/WebP, max 5MB per image
    - Store in GCS; return CDN URL
  - Profile fields are BRAND-SUPPLIED (distinct from platform-computed)
  - Cannot edit: reliability score, verified badge, platform metrics, public rating
- On profile update: recalculate completeness score (BO-ONB-04)
- Content moderation: new images queued for moderator review (MOD-01)
  - Image goes live immediately but moderated async (removed if policy-violating)

**Acceptance Criteria:**
- [ ] All profile fields editable by owner
- [ ] Images uploaded to CDN and served fast
- [ ] Invalid file types/sizes rejected (400)
- [ ] Platform-computed fields cannot be modified (no write path exists)
- [ ] New images queued for moderation (async, not blocking)
- [ ] Profile completeness score updates on change
- [ ] Brand-supplied content clearly distinct from platform-computed (provenance)

---

### 11.2 Fulfilment Modes & Coverage (BO-PRO-02) — MVP

#### Task 11.2.1: Mode & Coverage Configuration API

**Description:** Allow owner to declare which fulfilment modes they support and their geographic coverage area.

**Subtasks:**
- Create `BrandCoverage` model:
  - `brand` (FK), `branch` (FK, nullable)
  - `modes` (ArrayField: delivery/pickup/food/dine_in/service)
  - `coverage_type` (radius/polygon/neighborhoods)
  - `coverage_area` (GeometryField — polygon or point + radius)
  - `max_delivery_radius_km` (DecimalField, nullable)
- Create `POST /api/v1/brands/{brand_id}/coverage/` — declare coverage
- Create `PATCH /api/v1/brands/{brand_id}/coverage/{id}/` — update
- Coverage feeds the MatchingService: signals outside coverage → no match
- Per-branch support: each branch can have different coverage
- Mode availability feeds matching dimension

**Acceptance Criteria:**
- [ ] Modes and coverage configurable per brand (or per branch)
- [ ] Coverage area stored as PostGIS geometry
- [ ] Signals outside coverage are not matched (verified by MatchingService)
- [ ] Mode declared → that mode eligible for matching; undeclared → excluded
- [ ] Coverage changes take effect within 1 minute for new signals

---

### 11.3 Per-Branch Hours & Details (BO-PRO-05) — MVP

#### Task 11.3.1: Branch Hours Configuration

**Description:** Set operating hours per branch that control when signals can match.

**Subtasks:**
- Create `BranchHours` model:
  - `branch` (FK), `day_of_week` (IntegerField 0-6)
  - `open_time` (TimeField), `close_time` (TimeField)
  - `is_closed` (BooleanField — for holidays/special closures)
- Create `POST /api/v1/brands/{brand_id}/branches/{branch_id}/hours/` — set hours
- Create `PATCH` — update; `DELETE` — remove override (revert to defaults)
- Closed detection: Celery check or MatchingService query-time check
  - If current time is outside branch hours → exclude from matching
  - "Live status" toggle also available for ad-hoc closure (BS-PRO-01)

**Acceptance Criteria:**
- [ ] Hours configurable per day per branch
- [ ] Closed branches excluded from signal matching
- [ ] Ad-hoc closure (live toggle) overrides configured hours
- [ ] Timezone-aware (branch timezone, not UTC for display)
- [ ] Hours changes take effect within 1 minute

---

## WP12: Growth & Positioning

---

### 12.1 Reliability Guidance (BO-GRO-01) — MVP

#### Task 12.1.1: Actionable Improvement Suggestions

**Description:** Surface specific, data-backed guidance for improving reliability score.

**Subtasks:**
- Extend `GET /api/v1/brands/{brand_id}/analytics/reliability/` to include `improvement_guidance` array:
  - Each item: `{ "component": str, "current_value": float, "target": float, "suggestion": str, "impact_estimate": str }`
  - Logic: identify the 2-3 lowest components; generate actionable suggestions
  - Examples:
    - fulfilled_rate=82% → "You've cancelled 18% of orders. Improve stock accuracy to reduce cancellations."
    - offer_honor_rate=88% → "12% of your offers were withdrawn after sending. Send offers only when you can fulfil."
    - signal_response_rate=65% → "35% of matched signals got no response. Decline with a reason instead of ignoring."
- Platform-computed (owner cannot edit guidance or scores)
- Not punitive — framed as growth opportunity

**Acceptance Criteria:**
- [ ] Guidance tied to specific lowest components
- [ ] Actionable (specific suggestion, not generic "improve")
- [ ] Impact estimate shows what improvement would do to tier
- [ ] Cannot edit scores or guidance (read-only)
- [ ] Updated when reliability data changes (hourly computation)
- [ ] Accessible from reliability dashboard and onboarding flow

---

### 12.2 Reviews Management (BO-GRO-02) — MVP

#### Task 12.2.1: Review Visibility & Response API

**Description:** Allow owner to see all reviews on their products/brand and respond publicly.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/reviews/`
  - Returns: product reviews (at canonical or brand-owned level) + seller reviews (at brand level)
  - Each: rating, count, text, consumer display name (per privacy dials), date, brand response (if any)
  - Filterable: by product, by rating, by date range
- Create `POST /api/v1/brands/{brand_id}/reviews/{review_id}/respond/`
  - Body: `{ "response_text": str }` (max 500 chars)
  - One response per review; editable via PATCH
  - Owner CANNOT delete, edit, or hide the original review
- Create `POST /api/v1/brands/{brand_id}/reviews/{review_id}/flag/`
  - Routes to Content Moderator (25) for policy review
  - Flag reason: abusive/fake/irrelevant/other
- Rating always shown WITH count (never rating without count)

**Acceptance Criteria:**
- [ ] Owner sees all product + seller reviews
- [ ] Can respond publicly (once per review)
- [ ] CANNOT delete, edit, or hide original reviews
- [ ] Flagging routes to moderator (no instant removal)
- [ ] Rating always with count
- [ ] Reviews show per the target-aware model (canonical for retail, brand-owned for food)
- [ ] Consumer identity shown per their privacy dials only

---

### 12.3 Preferred-By Count (BO-GRO-03) — MVP

#### Task 12.3.1: Preferred/Favorited Count Display

**Description:** Show the owner how many consumers have favorited their brand.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/analytics/preferred-count/`
  - Returns: `{ "favorited_by_count": int }`
  - Computed from `ConsumerFavorite.objects.filter(brand=brand, is_active=True).count()`
- Display on brand dashboard as a growth metric
- Does NOT reveal WHO favorited (privacy-protected)
- Favorite ≠ Subscribe (separate models, separate counts)

**Acceptance Criteria:**
- [ ] Count of consumers who favorited the brand visible
- [ ] Individual consumer identities NOT exposed
- [ ] Updated in near-real-time (< 5 min lag)
- [ ] Distinct from subscribe count
- [ ] Displayed as a positive growth metric on dashboard

---

## WP13: Team Management (Remaining)

---

### 13.1 Invite Team Members (BO-TEM-01) — MVP

#### Task 13.1.1: Team Invitation API

**Description:** Allow owner to invite team members with specific roles and branch assignments.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/team/invite/`
  - Body: `{ "email": str, "role": "brand_admin"|"brand_staff", "branch_ids": [...], "attributes": [...] }`
  - Generate invitation token (24h expiry)
  - Send invitation email with link to accept
  - Create `TeamInvitation` model: brand, email, role, branch_ids, attributes, token, expires_at, status
- On invite acceptance: create `BrandUser` with specified role/branch
- Plan-gated attributes:
  - `rider` attribute: available on staff
  - `refund` attribute: available on admin (not staff — DB check constraint)
  - Other money attributes: owner-only (tier-gated)
- Validate: inviting a role the owner's plan supports (Basic may limit team size)

**Acceptance Criteria:**
- [ ] Invitation sent via email with accept link
- [ ] Token expires after 24h (re-invite required)
- [ ] Accepted invite creates user with correct role + branch assignment
- [ ] Money attributes tier-gated (staff cannot have refund/billing/payout)
- [ ] Plan limits enforced (if applicable)
- [ ] Duplicate email on same brand: 409
- [ ] All invitations audit-logged

---

### 13.2 Multi-Branch Setup (BO-TEM-02) — MVP

#### Task 13.2.1: Branch Management API

**Description:** Allow owner to create and manage multiple physical locations (branches).

**Subtasks:**
- Create `Branch` model:
  - `brand` (FK), `name`, `address`, `location` (PointField)
  - `coverage_area` (GeometryField), `is_active` (BooleanField)
  - `created_at`, `updated_at`
- Create `POST /api/v1/brands/{brand_id}/branches/` — create branch
- Create `PATCH /api/v1/brands/{brand_id}/branches/{id}/` — update
- Create `DELETE /api/v1/brands/{brand_id}/branches/{id}/` — deactivate (soft)
- Each branch: independent queue, coverage, hours, staff assignments
- Owner sees ALL branches; admin sees ALL branches; staff sees ASSIGNED branches only
- Signal matching considers branch-level coverage

**Acceptance Criteria:**
- [ ] Branches created with location and coverage area
- [ ] Staff scoped to assigned branches only (RLS enforced)
- [ ] Owner/admin see all branches
- [ ] Signal matching uses branch-level coverage for routing
- [ ] Deactivated branches excluded from matching
- [ ] Per-branch metrics available (BO-TEM-03)

---

### 13.3 Remove/Suspend Team Members (BO-TEM-04) — MVP

#### Task 13.3.1: Team Member Lifecycle API

**Description:** Suspend or revoke team member access with in-flight work handling.

**Subtasks:**
- Create `POST /api/v1/brands/{brand_id}/team/{user_id}/suspend/`
  - Immediately block access (JWT invalidation via blacklist)
  - In-flight work (open orders assigned to them): reassign to owner or next available admin
  - Status: suspended (can be reactivated)
- Create `POST /api/v1/brands/{brand_id}/team/{user_id}/revoke/`
  - Permanently remove from brand team
  - In-flight work reassigned
  - Cannot be re-added without fresh invitation
- Constraints:
  - Owner cannot be suspended or revoked by anyone (except platform Super Admin)
  - Delegate grant auto-revoked on suspension/revocation
  - In-flight orders NEVER orphaned (always reassigned)

**Acceptance Criteria:**
- [ ] Suspended user immediately loses access
- [ ] In-flight work reassigned (never orphaned)
- [ ] Owner cannot be suspended/revoked by admin/staff
- [ ] Revoked user cannot access brand; fresh invite required to rejoin
- [ ] Delegate grants auto-revoked on suspension
- [ ] JWT tokens invalidated immediately (within 1 request cycle)
- [ ] All suspensions/revocations audit-logged with reason

---

## WP14: Automation Detail (Remaining)

---

### 14.1 Automation Timing Controls (BO-AUT-02) — MVP

#### Task 14.1.1: Timing Configuration API

**Description:** Allow owner to configure when auto-offers fire: instantly, with a delay, or within business hours only.

**Subtasks:**
- Extend `AutomationRule` model with timing fields:
  - `timing` (CharField: instant/delayed/business_hours_only)
  - `delay_seconds` (IntegerField, used when timing=delayed)
  - `business_hours_start` (TimeField), `business_hours_end` (TimeField)
  - `business_days` (ArrayField of integers 0-6)
- Execution logic:
  - **instant**: fire immediately on match + guardrail pass
  - **delayed**: wait delay_seconds, then re-evaluate guardrails, then fire
  - **business_hours_only**: fire only within configured window; queue until window opens if match arrives outside
- Guardrails re-evaluated at SEND time (not at match time):
  - Stock may have changed during delay
  - Hours may have passed (now outside window)
  - If guardrail fails at send time: route to manual inbox

**Acceptance Criteria:**
- [ ] Instant: auto-offer fires within 1 second of match
- [ ] Delayed: fires after N seconds; guardrails re-checked before send
- [ ] Business hours: held until window; then fires with guardrail re-check
- [ ] Guardrails ALWAYS re-evaluated at actual send time
- [ ] Stock change during delay blocks the auto-offer (falls to manual)
- [ ] Outside business hours with instant timing: still sends (hours window is optional config)

---

### 14.2 Automation Guardrails (BO-AUT-03) — MVP

#### Task 14.2.1: Guardrail Evaluation Engine

**Description:** Evaluate all configured guardrails before each auto-offer fires; block offer if any fails.

**Subtasks:**
- Create `GuardrailEvaluator` service in `common/services/automation.py`
- Input: AutomationRule + SellerListing + Signal
- Checks (all must pass):
  - `price_floor_cents`: listing.price >= floor (reject below)
  - `price_ceiling_cents`: listing.price <= ceiling (reject above)
  - `min_margin_percent`: (listing.price - listing.cost) / listing.price >= min_margin (if cost data available)
  - `coverage_area_ids`: signal area within allowed coverage set
  - `time_windows`: current time within at least one allowed window
  - `stock_status`: listing must be in_stock at evaluation time
  - `capacity`: if brand has declared a capacity limit, not exceeded
- On any failure: return `{ "blocked": true, "failed_guardrails": [...], "fallback": "manual_inbox" }`
- Route signal to manual inbox (brand sees it in Signal Inbox)
- NEVER silently drop a signal (either auto-send or manual inbox)

**Acceptance Criteria:**
- [ ] All guardrails evaluated at send time (not creation time)
- [ ] Any single guardrail failure blocks the auto-offer
- [ ] Blocked signals route to manual inbox (never silently dropped)
- [ ] Failed guardrail reason logged (for automation performance analytics)
- [ ] Adding new guardrail types is extensible (plug-in pattern)
- [ ] Guardrail failure does NOT impact reliability (brand still has manual inbox option)

---

### 14.3 Automation Performance Analytics (BO-AUT-05) — FF

#### Task 14.3.1: Automation Analytics API

**Description:** Surface how automation is performing vs manual offers.

**Subtasks:**
- Create `GET /api/v1/brands/{brand_id}/analytics/automation/`
  - Returns:
    - `auto_offers_sent`: count of automated offers in period
    - `manual_offers_sent`: count of manual offers in period
    - `auto_win_rate`: % of auto-offers that were accepted by consumers
    - `manual_win_rate`: % of manual offers accepted
    - `auto_avg_response_time_seconds`: avg time from signal match to auto-offer sent
    - `manual_avg_response_time_seconds`: avg time for manual
    - `guardrail_blocks`: count of times guardrails blocked + breakdown by guardrail type
  - Period: 7d/30d/90d (param)
- Helps owner tune guardrails and decide if automation is helping

**Acceptance Criteria:**
- [ ] Win rate comparison between auto and manual clearly shown
- [ ] Response time advantage of automation visible
- [ ] Guardrail blocks broken down by type (helps owner relax over-tight guardrails)
- [ ] Data accurate to within 1 hour (not real-time, batch computed)
- [ ] Only available on Grow+ plans (automation entitlement required)
