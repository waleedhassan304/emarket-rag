# WBS — Brand Admin (Manager) Role (Developer Detail)

**Role Code:** `brand_admin`
**Phase:** MVP (core), FF (enhancements)
**Note:** Subset of Owner; superset of Staff. No billing/payouts/plan/deletion.

---

## WP1: Role Scope & Permissions

---

### 1.1 Admin Permission Scope (BA-ROLE-01) — MVP

#### Task 1.1.1: RBAC Permission Configuration

**Description:** Configure the `brand_admin` role in the RBAC system with exact permission boundaries — full operational access but NO billing/payout/plan/deletion.

**Subtasks:**
- Define `brand_admin` permission group in `common/permissions_rbac.py`
- Grant permissions: `view_signals`, `send_offers`, `manage_catalog`, `manage_orders`, `manage_disputes`, `issue_refunds`, `view_analytics`, `manage_profile`, `manage_branches`, `manage_automation_guardrails`
- DENY permissions: `manage_billing`, `access_payouts`, `change_plan`, `delete_brand`, `invite_owner_delegate`
- Create middleware that evaluates brand-context role (a user may be admin on Brand A but owner on Brand B)
- Server-side enforcement: every API view checks permission before execution

**Acceptance Criteria:**
- [ ] Admin can access: catalog, orders, disputes/refunds, analytics, profile, branches, automation guardrails
- [ ] Admin cannot access: billing config, payout account, plan selection, brand deletion — returns 403 with "Owner-only" message
- [ ] Enforcement is at the API layer (not just UI hiding)
- [ ] A direct API call with admin JWT to an owner-only endpoint returns 403
- [ ] Admin inherits ALL staff permissions (superset guarantee)
- [ ] Permission evaluation resolves per-brand (multi-brand users get correct scope per brand)

---

#### Task 1.1.2: Admin UI Navigation Scoping

**Description:** Ensure the frontend hides owner-only navigation items for admin users while still showing all operational surfaces.

**Subtasks:**
- Frontend: fetch user's effective permissions on login
- Conditionally render navigation:
  - SHOW: Catalog, Orders, Disputes, Analytics, Profile, Branches, Automation
  - HIDE: Billing, Payouts, Plan, Brand Deletion
- If admin navigates to a hidden route via URL: show "Access Denied" page

**Acceptance Criteria:**
- [ ] Admin sees operational nav items only
- [ ] Owner-only items are not rendered (not just grayed out)
- [ ] Direct URL navigation to hidden routes shows access-denied page
- [ ] No client-side-only enforcement (server validates independently)

---

### 1.2 Anti-Spam Exact-Match Acknowledgement (BA-ROLE-02) — MVP

#### Task 1.2.1: Exact-Match Enforcement Visibility

**Description:** Ensure the admin understands that signals only reach the brand through exact catalog matches — there is no broadcast mechanism.

**Subtasks:**
- Display "Signals arrive only when your catalog matches" info panel in signal inbox
- Catalog coverage indicator: show how many signal categories the brand's catalog covers
- No "send to all" or "broadcast" button exists anywhere in the admin portal
- API: `POST /offers/` validates that the referenced signal was genuinely matched to this brand

**Acceptance Criteria:**
- [ ] No broadcast/blast mechanism exists in UI or API
- [ ] Offer creation API rejects offers on signals not matched to this brand (403)
- [ ] Admin can see coverage guidance ("Your catalog covers X of Y active categories in your area")
- [ ] Attempting to widen catalog increases matched signals through the match engine only

---

## WP2: Signal Inbox & Offers

---

### 2.1 Live Matched-Signal Feed (BA-SIG-01) — MVP

#### Task 2.1.1: Real-Time Signal Inbox API

**Description:** Create the endpoint and WebSocket channel that streams matched signals to the brand admin in real-time.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/signals/inbox/` — paginated list of active matched signals
- Query: `SignalMatch.objects.filter(brand=brand, signal__status='waiting').select_related('signal')`
- Each item includes: signal.item, signal.spec, signal.condition, signal.mode, signal.area, signal.expires_at, signal.urgency_tier
- EXCLUDE: any buyer reputation/standing/tier information
- Create WebSocket channel `brand_signals.{brand_id}` for real-time new signal pushes
- When a signal expires or is fulfilled: push removal event

**Acceptance Criteria:**
- [ ] Only exact-matched, active signals appear
- [ ] Buyer reputation is NEVER visible (no consumer tier, no order count, no ranking band)
- [ ] New signals appear within 3 seconds of match via WebSocket
- [ ] Expired/fulfilled signals are removed in real-time
- [ ] Scoped to the admin's brand across all branches
- [ ] Paginated (default 20 per page) with cursor-based pagination

---

#### Task 2.1.2: Signal Detail View

**Description:** Create endpoint to view full signal details for the admin to assess fit before responding.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/signals/inbox/{signal_match_id}/`
- Return: item, spec (full detail), condition, mode, area, timing/urgency, time remaining
- Include: which catalog listing triggered the match
- EXCLUDE: buyer identity, buyer reputation, buyer history
- Show any buyer-supplied free-text notes (labelled as buyer-supplied, distinct from catalog data)

**Acceptance Criteria:**
- [ ] Full signal spec is visible for offer assessment
- [ ] The matched listing is identified (so admin knows which catalog item to pre-fill from)
- [ ] No buyer reputation or identity visible
- [ ] Buyer-supplied notes are clearly labelled as such (provenance)
- [ ] Time remaining until signal expiry is shown

---

### 2.2 Send Pre-Filled Offer (BA-SIG-03) — MVP

#### Task 2.2.1: Offer Creation API (Pre-Filled from Catalog)

**Description:** Create the offer submission endpoint that pre-fills from the matched seller_listing and allows optional adjustments.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/offers/`
- Request body: `{ "signal_match_id": str, "listing_id": str, "price": optional, "eta_minutes": optional, "terms": optional }`
- On creation:
  - Validate: signal_match exists and signal is still active (not expired/cancelled/fulfilled)
  - Validate: listing is active and in-stock
  - Pre-fill price/ETA/terms from listing if not provided in request
  - Validate price against configured floors (if price provided)
  - Check for duplicate offer (one active offer per brand per signal)
  - Create `Offer` record: status=`active`, linked to signal + listing + brand
  - Record `offer_sent_at` timestamp for responsiveness metrics
  - Push offer to consumer via WebSocket
- Return 201 with offer object

**Acceptance Criteria:**
- [ ] Offer pre-fills from listing when optional fields are omitted
- [ ] Custom price below floor is rejected (400)
- [ ] Expired signal returns 410 "Signal expired"
- [ ] Out-of-stock listing returns 409 "Listing unavailable"
- [ ] Duplicate offer on same signal returns 409 "Offer already exists"
- [ ] Sending is FREE (no charge, no volume cap)
- [ ] `offer_sent_at` recorded for responsiveness metric calculation
- [ ] Consumer receives the offer in real-time

---

### 2.3 Edit/Withdraw Offer (BA-SIG-04) — MVP

#### Task 2.3.1: Offer Edit API

**Description:** Allow admin to modify an active (unaccepted) offer's terms.

**Subtasks:**
- Create `PATCH /api/v1/brand/{brand_id}/offers/{offer_id}/`
- Allow editing: price, eta_minutes, terms (only while status=`active`)
- Validate price against floor
- Notify consumer of updated offer terms
- Record edit timestamp

**Acceptance Criteria:**
- [ ] Active offer can be edited; consumer sees updated terms
- [ ] Accepted offer cannot be edited (409)
- [ ] Price below floor rejected (400)
- [ ] Edit is timestamped and auditable

---

#### Task 2.3.2: Offer Withdrawal API

**Description:** Allow admin to withdraw an offer with a consequence warning.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/offers/{offer_id}/withdraw/`
- Request body: `{ "confirm_honor_impact": true }` (must acknowledge the ding)
- If `confirm_honor_impact` is false/missing: return 400 "Must acknowledge offer-honor impact"
- On withdrawal:
  - Set offer status=`withdrawn`
  - Record `offer_honor_event` (negative, feeds reliability computation)
  - Notify consumer that the offer was withdrawn
  - If offer was already accepted: reject withdrawal, return 409 "Use cancellation flow"

**Acceptance Criteria:**
- [ ] Withdrawal requires explicit acknowledgement of honor impact
- [ ] Offer status becomes `withdrawn`
- [ ] Offer-honor event recorded (feeds recency-weighted ~90d reliability)
- [ ] Consumer is notified
- [ ] Already-accepted offers cannot be withdrawn (routed to cancellation)
- [ ] Withdrawal is timestamped and auditable

---

### 2.4 Mandatory Response Duty (BA-SIG-04b) — MVP

#### Task 2.4.1: Response Tracking System

**Description:** Track every matched signal's resolution status and compute signal-response rate and decline rate.

**Subtasks:**
- Add fields to `SignalMatch` model:
  - `response_type` (CharField: offer_sent / declined_with_reason / non_response)
  - `decline_reason_code` (CharField, nullable, choices: out_of_stock / capacity_full / outside_hours / price_mismatch / other)
  - `responded_at` (DateTimeField, nullable)
- Create `POST /api/v1/brand/{brand_id}/signals/inbox/{signal_match_id}/decline/`
  - Require `decline_reason_code`
  - Set response_type=`declined_with_reason`, responded_at=now()
- On signal expiry without response: set response_type=`non_response`
- Compute brand-level metrics:
  - `signal_response_rate = (offer_sent + declined) / total_matched`
  - `decline_rate = declined / total_matched` (broken down by reason)
  - `non_response_rate = non_response / total_matched`
- Non-response impacts brand standing (never buyer)

**Acceptance Criteria:**
- [ ] Every matched signal eventually resolves to offer_sent, declined_with_reason, or non_response
- [ ] Decline requires a reason code from the defined list
- [ ] Non-response is recorded automatically on signal expiry
- [ ] signal_response_rate and decline_rate are visible to admin in the reliability dashboard
- [ ] Non-response NEVER impacts the buyer's standing
- [ ] Metrics update within 1 hour of the event

---

### 2.5 Manual-Review Delay (BA-SIG-04c) — MVP

#### Task 2.5.1: Review Delay Configuration

**Description:** Allow admins on automation-enabled plans to set a manual review delay that holds signals before auto-firing.

**Subtasks:**
- Add `manual_review_delay_mins` field to brand automation config (IntegerField, default=0)
- On signal match for a brand with delay > 0:
  - Hold signal in "under review" state for the configured minutes
  - Start a countdown timer
  - If admin responds (offer or decline) within the window: use their response
  - If window expires without response: auto-fire the pre-configured offer
  - Record response_type=`offer_sent` (window expiry counts as a response)
- Clamp delay to signal's remaining lifetime (delay cannot exceed signal expiry)

**Acceptance Criteria:**
- [ ] Configured delay holds the signal for the specified minutes
- [ ] Admin can respond during the window (overrides auto-fire)
- [ ] Window expiry auto-fires the offer (response duty never missed)
- [ ] Delay clamped to signal lifetime (no auto-fire after signal expired)
- [ ] Only available on plans with automation entitlement

---

### 2.6 "Why Did I Match?" Diagnostic (BA-SIG-04d) — MVP

#### Task 2.6.1: Routing Diagnostic API

**Description:** Create an endpoint that explains why a specific signal was routed to this brand.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/signals/inbox/{signal_match_id}/diagnostic/`
- Return:
  - `matched_listing_id`: which listing triggered the match
  - `qualification_checks`: `{ stock: "in_stock", hours: "open", capacity: "available", mode: "delivery", range: "within_coverage" }`
  - `config_snapshot_at`: timestamp of the config used for this routing decision
  - `config_values`: the coverage, hours, stock status AT routing time
- For signals NOT received: `GET /api/v1/brand/{brand_id}/signals/missed/{signal_id}/diagnostic/`
  - Explain WHY it was not matched (no listing match, out of range, closed, etc.)
- NEVER expose consumer identity or consumer standing

**Acceptance Criteria:**
- [ ] Admin can see exactly which listing matched and which checks passed
- [ ] Config snapshot shows the state at routing time (not current state)
- [ ] If routing used stale config: admin can raise an appeal
- [ ] Missed signals show the specific reason they were not matched
- [ ] No consumer identity or reputation exposed
- [ ] Response is useful for fixing catalog/coverage gaps

---

## WP3: Catalog Management

---

### 3.1 Add/Edit/Remove Listings (BA-CAT-01) — MVP

#### Task 3.1.1: Seller Listing CRUD API

**Description:** Full CRUD for catalog listings that drive signal matching and offer pre-fill.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/catalog/` — list all listings (paginated, filterable)
- Create `POST /api/v1/brand/{brand_id}/catalog/` — add a listing
  - For retail: require `canonical_product_id` (attach to existing canonical product)
  - For food/services: create a brand-owned item (no canonical product required)
  - Fields: title, description, specs (JSON), condition, price, eta_minutes, modes, stock_status
- Create `PATCH /api/v1/brand/{brand_id}/catalog/{listing_id}/` — edit listing
  - Editing updates matching eligibility for future signals
- Create `DELETE /api/v1/brand/{brand_id}/catalog/{listing_id}/` — soft-delete listing
  - Stops matching; preserves historical orders/reviews
- Serializer validates all required fields per vertical type

**Acceptance Criteria:**
- [ ] Retail listings require a canonical_product_id; food/services do not
- [ ] Editing a listing changes which future signals match
- [ ] Deleting a listing stops matching but preserves history
- [ ] Reviews at canonical product level remain intact after listing deletion
- [ ] Brand-supplied fields are stored distinctly from platform-computed data (provenance)
- [ ] Duplicate listings for the same SKU are prevented (unique constraint on brand + canonical_product)

---

### 3.2 Availability/Stock Status (BA-CAT-02) — MVP

#### Task 3.2.1: Stock Status Toggle API

**Description:** Allow toggling a listing's availability to immediately affect matching.

**Subtasks:**
- Create `PATCH /api/v1/brand/{brand_id}/catalog/{listing_id}/stock/`
  - Body: `{ "in_stock": true/false }`
- When in_stock=false:
  - Exclude from signal matching immediately
  - Block any pending auto-offers for this listing
  - If offers are already out: they remain valid (brand can withdraw separately)
- When in_stock=true: resume matching

**Acceptance Criteria:**
- [ ] Out-of-stock listing is excluded from ALL matching (manual and auto offers)
- [ ] Stock change takes effect within 1 second (no delay)
- [ ] Automation guardrail respects stock status (never auto-offers on out-of-stock)
- [ ] Toggle is recorded with actor + timestamp (audit)

---

## WP4: Order Management

---

### 4.1 Order Queue (BA-ORD-01) — MVP

#### Task 4.1.1: Brand Order Queue API

**Description:** Create the order queue view showing all orders across the brand's lifecycle stages.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/orders/` — paginated, filterable by status/mode/branch
- Return: order_id, consumer display (per progressive reveal), items, mode, current_status, created_at, branch
- Statuses: confirmed → preparing → ready → handoff/shipped → completed/cancelled
- WebSocket channel `brand_orders.{brand_id}` for new order arrivals
- Filter by branch if multi-branch

**Acceptance Criteria:**
- [ ] All active + recent orders shown across all branches
- [ ] Real-time new order notifications via WebSocket
- [ ] Filterable by status, mode, branch
- [ ] Consumer identity shown ONLY per progressive reveal rules (not full identity at order creation)

---

#### Task 4.1.2: Order Status Advancement API

**Description:** Allow admin to advance an order through its lifecycle stages.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/advance/`
  - Body: `{ "new_status": "preparing" | "ready" | "shipped" | "completed" }`
- Validate: transition is valid for current status + mode
- Mode-specific rules:
  - Pickup: confirmed → preparing → ready → (collection code scan releases escrow)
  - Delivery: confirmed → preparing → shipped (requires tracking) → (courier releases escrow)
  - Food: confirmed → preparing → ready → completed (releases escrow on completion)
- Status update pushes to consumer in real-time
- "Shipped" requires tracking info (carrier + tracking number)
- Delivery mode: "completed" status does NOT release escrow (courier-gated)

**Acceptance Criteria:**
- [ ] Valid transitions succeed; invalid transitions return 400
- [ ] Consumer receives real-time status update
- [ ] "Shipped" without tracking info returns 400
- [ ] Delivery mode: admin CANNOT trigger escrow release via status advancement
- [ ] Food mode: "completed" releases escrow
- [ ] Pickup mode: release requires collection code scan (separate endpoint)
- [ ] Each advancement is timestamped and attributed to the acting admin

---

### 4.2 Courier-Gated Delivery Release (BA-ORD-06) — MVP

#### Task 4.2.1: Delivery Escrow Protection

**Description:** Ensure the admin portal has NO mechanism to release escrow on a shipped delivery order.

**Subtasks:**
- In the order detail view for delivery orders:
  - Display: "Escrow releases when the buyer confirms receipt or the courier enters the delivery code"
  - NO "Mark Delivered" or "Release Funds" button for delivery mode
- API enforcement: reject any attempt to set delivery order to "completed" directly
  - Return 403 "Delivery escrow is courier-gated. Funds release on buyer confirmation or courier code entry."
- Show which confirmation tier is pending:
  - "Awaiting buyer confirmation or courier delivery code"
  - "Third-party tracking shows delivered — backstop clock started"
  - "Auto-release in X hours/days"

**Acceptance Criteria:**
- [ ] No UI affordance exists to release delivery escrow
- [ ] API rejects status=completed for delivery orders from admin (403)
- [ ] Admin can see the current confirmation tier status (informational)
- [ ] Admin understands they cannot override this (clear messaging)
- [ ] Pickup and food modes still have their release mechanisms (code scan / completion)

---

## WP5: Disputes & Refunds

---

### 5.1 Handle Disputes (BA-DIS-01) — MVP

#### Task 5.1.1: Brand-Side Dispute View

**Description:** Show incoming disputes on the admin's orders with context and response options.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/disputes/` — list all disputes on brand's orders
- Each dispute shows: order reference, buyer's reason, current status, response deadline
- Create `GET /api/v1/brand/{brand_id}/disputes/{dispute_id}/` — detail with full context
- When a dispute is open: escrow is held (visible to admin)
- Admin can: upload evidence, accept responsibility (trigger refund), or contest

**Acceptance Criteria:**
- [ ] Admin sees all disputes on their brand's orders
- [ ] Escrow hold status is clearly shown
- [ ] Response deadline is visible
- [ ] Buyer reputation is NOT shown as a factor in the dispute view
- [ ] Admin can respond with evidence or accept/contest

---

### 5.2 Issue Order-Level Refunds (BA-DIS-02) — MVP

#### Task 5.2.1: Operational Refund API

**Description:** Allow admin to issue refunds on specific orders (operational action, NOT billing access).

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/refund/`
  - Body: `{ "amount_cents": int, "reason": str }` (full or partial)
  - Validate: amount <= order's eligible escrow amount
  - Validate: admin has `refund` attribute (not available to staff)
  - Execute: move funds back to consumer's original payment method
  - Record: actor, amount, reason, order_id in audit log
- For above-threshold refunds: require dual-control (two authorized approvers)
  - Return 202 "Pending second approval" if above threshold
  - Create `DualControlRequest` for the second approver

**Acceptance Criteria:**
- [ ] Admin can refund up to the order's eligible escrow amount
- [ ] Refund is recorded in transaction history
- [ ] Amount > order escrow is rejected (400)
- [ ] Above-threshold amount requires dual-control (second approver)
- [ ] Staff CANNOT access this endpoint (403 — money attributes invalid on staff)
- [ ] Refund does NOT grant billing/payout access (distinct capabilities)
- [ ] Refund to original payment method; fallback path for unavailable methods

---

## WP6: Analytics & Insights

---

### 6.1 Loss-Reason Analytics (BA-ANA-01) — MVP

#### Task 6.1.1: Loss Reason Computation & API

**Description:** For each lost offer, compute and store the platform-determined loss reason.

**Subtasks:**
- When an offer loses (another offer on the same signal is accepted):
  - Compare losing offer to winning offer on: reliability, fit, price, speed
  - Classify primary loss reason:
    - `slower_response` — winning offer arrived significantly earlier
    - `higher_price` — winning offer was cheaper with similar fit
    - `lower_reliability` — winning brand had higher reliability tier
    - `out_of_coverage` — winning offer had better area match
    - `indeterminate` — no clear single reason
  - Store on the `Offer` record: `loss_reason` field
- Create `GET /api/v1/brand/{brand_id}/analytics/loss-reasons/`
  - Returns aggregated loss reasons over a selectable period
  - Breakdown: `{ "slower_response": 23, "higher_price": 15, "lower_reliability": 8, ... }`
  - Support date range filter and per-branch breakdown

**Acceptance Criteria:**
- [ ] Every lost offer has a loss_reason assigned
- [ ] Aggregation API returns correct counts per reason
- [ ] Platform-computed (read-only; admin cannot edit)
- [ ] No boosted-placement mechanism attributed (none exists)
- [ ] Sparse data shows "insufficient data" indicator

---

### 6.2 Reliability Dashboard (BA-ANA-02) — MVP

#### Task 6.2.1: Reliability Score API

**Description:** Expose the brand's platform-computed reliability score with component breakdown to the admin.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/analytics/reliability/`
- Return:
  - `overall_score`: float (0-100)
  - `tier`: "highly_reliable" | "reliable" | "new"
  - `components`:
    - `fulfilled_rate`: % of accepted orders fulfilled
    - `on_time_rate`: % delivered within promised ETA
    - `as_described_rate`: % without bait-and-switch disputes
    - `offer_honor_rate`: % of sent offers not withdrawn
    - `signal_response_rate`: % of matched signals with a response (offer or decline)
    - `inverse_dispute_rate`: 1 - (disputes / completed orders)
  - `recency_window`: "90 days"
  - `data_points`: number of qualifying events in the window
  - `improvement_guidance`: array of actionable suggestions based on lowest components
- Read-only: no edit capability

**Acceptance Criteria:**
- [ ] Score is platform-computed, recency-weighted over ~90 days
- [ ] Components are individually visible for targeted improvement
- [ ] Tier boundaries: 95%+ = highly_reliable, 85%+ = reliable, else = new
- [ ] New brands with insufficient history show "new" tier with "insufficient data" note
- [ ] Admin CANNOT edit any reliability value
- [ ] Improvement guidance ties to specific components (e.g., "Your on-time rate is 78% — focus on accurate ETAs")
- [ ] signal_response_rate and decline_rate are first-class reliability metrics (MVP)

---

## WP7: Automation Oversight

---

### 7.2 Adjust Guardrails (BA-AUT-02) — MVP

#### Task 7.2.1: Guardrail Configuration API

**Description:** Allow admin to configure automation guardrails (price floors, coverage, timing) where the plan permits.

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/automation/guardrails/` — current config
- Create `PATCH /api/v1/brand/{brand_id}/automation/guardrails/` — update
- Configurable fields:
  - `price_floor_cents`: minimum offer price (auto-offer blocked below this)
  - `price_ceiling_cents`: maximum offer price
  - `min_margin_percent`: minimum margin (requires cost data)
  - `coverage_area_ids`: restrict auto-offers to specific areas
  - `time_windows`: array of `{ "start": "09:00", "end": "22:00", "days": [1,2,3,4,5] }`
- Validation:
  - floor <= ceiling
  - time windows don't overlap
  - coverage areas are within brand's declared coverage
- Plan check: if brand is on Basic, return 403 "Upgrade to Grow+ for automation"
- Changes apply to SUBSEQUENT auto-offers only (not already-sent)

**Acceptance Criteria:**
- [ ] Admin on Grow+ can configure all guardrail fields
- [ ] Admin on Basic gets 403 with upgrade prompt
- [ ] Floor > ceiling rejected (400)
- [ ] Auto-offers breaching any guardrail are blocked and fall back to manual inbox
- [ ] Guardrail changes audited (who changed what, when)
- [ ] No guardrail grants placement advantage — automation competes on speed only

---

## WP8: Profile & Presence

---

### 8.1 Edit Brand Profile (BA-PRO-01) — MVP

#### Task 8.1.1: Brand Profile CRUD API

**Description:** Allow admin to manage the brand's public-facing profile content.

**Subtasks:**
- Create `PATCH /api/v1/brand/{brand_id}/profile/`
- Editable fields: cover_image, logo, gallery (array of images), description, tags
- File upload: validate type (JPEG/PNG/WebP), size (max 5MB per image, max 10 gallery images)
- Store images in GCS; return CDN URLs
- Update completeness score on change
- CANNOT edit: reliability score, verified badge, platform-computed metrics

**Acceptance Criteria:**
- [ ] Images uploaded and served via CDN
- [ ] Invalid file types/sizes rejected with clear error
- [ ] Completeness score updates when profile fields are filled
- [ ] Reliability/badge/platform data cannot be modified through this endpoint
- [ ] Brand-supplied content is stored distinctly from platform-computed data

---

### 8.3 Respond to Reviews (BA-PRO-03) — MVP

#### Task 8.3.1: Review Response API

**Description:** Allow admin to respond to customer reviews without editing or deleting them.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/reviews/{review_id}/respond/`
  - Body: `{ "response_text": str }` (max 500 chars)
- Validate: review is on a product/seller associated with this brand
- One response per review (edit allowed, no delete of the original review)
- Create `GET /api/v1/brand/{brand_id}/reviews/` — list reviews with responses
  - Show: product/seller reviews separately (two review types)
  - Include: rating, count, review text, brand response (if any)
- Flag endpoint: `POST /api/v1/brand/{brand_id}/reviews/{review_id}/flag/`
  - Routes to Content Moderator for policy review

**Acceptance Criteria:**
- [ ] Admin can respond to reviews publicly
- [ ] Admin CANNOT edit or delete the original review
- [ ] Reviews show at canonical product level (retail) or brand-owned item (food)
- [ ] Seller reviews shown separately from product reviews
- [ ] Flagging routes to moderator, not instant removal
- [ ] Rating always shown with count

---

## WP9: Notifications

---

### 9.1 Real-Time Operational Notifications (BA-NOT-01) — MVP

#### Task 9.1.1: Admin Notification System

**Description:** Push real-time notifications for key operational events.

**Subtasks:**
- WebSocket channel `brand_notifications.{brand_id}.{user_id}`
- Events to push:
  - `new_matched_signal` — new signal in inbox
  - `offer_won` — consumer accepted our offer (new order!)
  - `order_status_change` — consumer-side action on an order
  - `dispute_opened` — new dispute on our order
  - `new_review` — new review posted
- Push notification (FCM/APNS) for mobile if brand app exists
- Buyer reputation NEVER included in any notification content
- When brand is closed: suppress `new_matched_signal` notifications

**Acceptance Criteria:**
- [ ] Admin receives real-time notifications for all key events
- [ ] Buyer reputation is never in notification content
- [ ] Closed brand doesn't receive new-signal notifications
- [ ] Notifications are scoped to the admin's brand
- [ ] High-volume batching prevents notification storms (max 5/minute, coalesce beyond that)
