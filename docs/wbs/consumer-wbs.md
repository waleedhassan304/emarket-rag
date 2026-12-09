# WBS — Consumer Role (Developer Detail)

**Role Code:** `consumer`
**Phase:** MVP (core), FF (enhancements), V2 (horizon)

---

## WP1: Account & Authentication

---

### 1.1 Consumer Signup (C-ACC-01) — MVP

#### Task 1.1.1: OTP-Based Registration API

**Description:** Create a REST endpoint that accepts a phone number or email, generates a one-time verification code, sends it via SMS/email, and creates a provisional (unverified) consumer account.

**Subtasks:**
- Create `POST /api/v1/auth/register/` endpoint in `consumer_service`
- Accept `identifier` (phone or email) and `identifier_type` (phone/email)
- Validate identifier format (E.164 for phone, RFC 5322 for email)
- Generate a 6-digit OTP with 5-minute TTL, store in Redis with key `otp:{identifier}`
- Create a provisional `ConsumerAccount` record with `status=provisional`, `email_verified=False` or `phone_verified=False`
- Dispatch OTP via SMS gateway (for phone) or email service (for email)
- Return `201 Created` with `{ "message": "OTP sent", "expires_in": 300 }`
- Rate-limit: max 3 OTP requests per identifier per 10 minutes

**Acceptance Criteria:**
- [ ] Valid phone/email returns 201 and OTP is received within 30 seconds
- [ ] Invalid format returns 400 with field-level error
- [ ] Duplicate identifier (already verified account) returns 409 with "account exists, please sign in"
- [ ] 4th OTP request within 10 minutes returns 429
- [ ] Provisional account is created in DB with `status=provisional`
- [ ] OTP is stored in Redis with 5-minute TTL
- [ ] No account details are revealed for unverified identifiers (privacy)

---

#### Task 1.1.2: OTP Verification & Account Activation

**Description:** Create an endpoint that verifies the OTP, activates the provisional account, and issues a JWT session token.

**Subtasks:**
- Create `POST /api/v1/auth/verify-otp/` endpoint
- Accept `identifier` and `otp_code`
- Look up OTP in Redis by `otp:{identifier}`
- If match: set `ConsumerAccount.status=active`, mark identifier as verified, delete OTP from Redis
- Issue JWT access token (15min) + refresh token (7d)
- If no match: increment attempt counter; after 5 failures, lock the OTP and require a new one
- Log successful verification event

**Acceptance Criteria:**
- [ ] Correct OTP returns 200 with `{ "access_token": "...", "refresh_token": "...", "expires_in": 900 }`
- [ ] Account status changes to `active` in DB
- [ ] Incorrect OTP returns 401; attempt counter increments
- [ ] After 5 incorrect attempts, OTP is invalidated; returns 403 "OTP locked, request a new one"
- [ ] Expired OTP (>5 min) returns 410 "OTP expired"
- [ ] Cannot re-verify an already-active account with the same OTP flow

---

#### Task 1.1.3: Provisional Account Cleanup

**Description:** Implement a scheduled Celery task that purges provisional accounts older than 24 hours that were never verified.

**Subtasks:**
- Create Celery periodic task `cleanup_provisional_accounts` running every hour
- Query `ConsumerAccount.objects.filter(status='provisional', created_at__lt=now()-24h)`
- Hard-delete these records (no soft-delete needed — they have no activity)
- Log count of purged records

**Acceptance Criteria:**
- [ ] Provisional accounts older than 24h are removed every hour
- [ ] Active accounts are never touched
- [ ] Task completes in < 30 seconds for up to 10,000 records

---

#### Task 1.1.4: Returning User Authentication

**Description:** Create sign-in flow for returning users (OTP-based, same as signup but routes to sign-in).

**Subtasks:**
- Create `POST /api/v1/auth/login/` endpoint
- Accept `identifier` → if account exists and is active, send OTP
- If account doesn't exist, return generic "OTP sent" (no account enumeration)
- Verification flow reuses Task 1.1.2 endpoint
- On successful verification, issue new JWT tokens

**Acceptance Criteria:**
- [ ] Existing user receives OTP and can sign in
- [ ] Non-existent identifier receives same response (no enumeration)
- [ ] JWT issued on successful OTP verification
- [ ] Old sessions are NOT invalidated (multi-device support)

---

#### Task 1.1.5: Session Token Refresh

**Description:** Implement JWT refresh token endpoint.

**Subtasks:**
- Create `POST /api/v1/auth/refresh/` endpoint
- Accept valid refresh token → issue new access token
- If refresh token expired → return 401, require re-authentication

**Acceptance Criteria:**
- [ ] Valid refresh token returns new access token
- [ ] Expired refresh token returns 401
- [ ] Revoked refresh token returns 401

---

### 1.2 Profile Setup & Defaults (C-ACC-02) — MVP

#### Task 1.2.1: Consumer Profile Model

**Description:** Add profile fields to the consumer model for display identity, location granularity, default area, and biometric threshold.

**Subtasks:**
- Add fields to `ConsumerAccount` (or a related `ConsumerProfile` model):
  - `display_identity` (CharField, choices: `full_name`, `first_name_only`, `anonymous`, default=`anonymous`)
  - `location_granularity` (CharField, choices: `exact`, `area`, `city`, default=`city`)
  - `default_area` (ForeignKey to Area or polygon field)
  - `biometric_threshold_cents` (IntegerField, default=0 meaning always require)
  - `profile_completed` (BooleanField, default=False)
- Generate migration

**Acceptance Criteria:**
- [ ] Migration applies cleanly
- [ ] Default values are privacy-protective (anonymous + city)
- [ ] Fields are nullable where appropriate for progressive setup

---

#### Task 1.2.2: Profile Setup API

**Description:** Create endpoints to read and update consumer profile defaults.

**Subtasks:**
- Create `GET /api/v1/consumer/profile/` — returns current profile
- Create `PATCH /api/v1/consumer/profile/` — updates any subset of fields
- Validate `display_identity` is one of allowed choices
- Validate `location_granularity` is one of allowed choices
- Validate `biometric_threshold_cents` >= 0
- Changes apply to FUTURE signals only (never retroactive)

**Acceptance Criteria:**
- [ ] PATCH with valid fields returns 200 with updated profile
- [ ] Invalid choice returns 400 with field-level error
- [ ] Unauthenticated request returns 401
- [ ] Active signals are NOT modified when defaults change
- [ ] Skipping profile setup (all fields null) results in privacy-protective defaults being applied on signal creation

---

### 1.3 Data Export & Deletion (C-ACC-03) — MVP

#### Task 1.3.1: Data Export Request & Job

**Description:** Create an endpoint to request a data export and a Celery task that compiles the consumer's data into a downloadable JSON file.

**Subtasks:**
- Create `POST /api/v1/consumer/data-export/` — creates an export request
- Create `DataExportRequest` model (consumer FK, status, created_at, completed_at, file_url)
- Create Celery task `compile_consumer_data_export`:
  - Gather: profile, signals, accepted offers, orders, disputes, reviews, payment metadata (no raw card numbers)
  - Package as JSON
  - Upload to secure storage (GCS) with a signed URL (24h expiry)
  - Update `DataExportRequest.status=completed`, set `file_url`
  - Send push notification to consumer
- Create `GET /api/v1/consumer/data-export/{id}/` — returns status + download link when ready

**Acceptance Criteria:**
- [ ] POST returns 202 with request ID
- [ ] Celery task completes within 5 minutes for a consumer with 1000 orders
- [ ] Downloaded JSON contains all consumer data categories
- [ ] No other user's PII appears in the export
- [ ] Signed URL expires after 24 hours
- [ ] Requesting while one is in progress returns 409

---

#### Task 1.3.2: Account Deletion (Soft-Delete + PII Erasure)

**Description:** Implement account deletion that soft-deletes consumer records and erases PII while retaining de-identified financial records.

**Subtasks:**
- Create `POST /api/v1/consumer/delete-account/` endpoint
- Check for open orders/disputes — if found, return 409 "Cannot delete while orders/disputes are open"
- If clear:
  - Set `ConsumerAccount.status=deleted`, `deleted_at=now()`
  - Soft-delete signals, offers (set `is_deleted=True`)
  - Erase PII fields: `full_name=None`, `email=hash(email)`, `phone=hash(phone)`, `address=None`
  - Retain de-identified financial records (order amounts, escrow ledger entries with consumer FK nullified)
  - Purge signals from brand dashboards in real-time (WebSocket event)
  - Revoke all JWT tokens (add to blacklist)
- Create Celery task for the heavy lifting (cascade, purge)

**Acceptance Criteria:**
- [ ] Active orders/disputes block deletion with clear error message
- [ ] After deletion: PII fields are null/hashed, account status is `deleted`
- [ ] Signals disappear from brand dashboards within 5 seconds
- [ ] JWT tokens are invalidated immediately
- [ ] Financial records remain with de-identified consumer reference
- [ ] Re-signup with same phone creates a brand new account (no history recovery)

---

## WP2: Signals & Intent

---

### 2.1 Post a Signal (C-SIG-01) — MVP

#### Task 2.1.1: Signal Model & Creation API

**Description:** Create the Signal model and a REST endpoint for consumers to post a signal describing what they want.

**Subtasks:**
- Create `Signal` model in `common/models.py`:
  - `consumer` (FK to ConsumerAccount)
  - `item` (TextField — what they want)
  - `spec` (JSONField — structured specifications)
  - `condition` (CharField, choices: new/used/any)
  - `mode` (CharField, choices: delivery/pickup/food/service)
  - `area` (GeometryField or FK to Area)
  - `status` (CharField: waiting/offers_received/expired/cancelled/fulfilled)
  - `identity_level` (CharField: full_name/first_name_only/anonymous)
  - `location_granularity` (CharField: exact/area/city)
  - `expires_at` (DateTimeField, default=created_at + 24h)
  - `created_at`, `updated_at`
- Create `POST /api/v1/signals/` endpoint:
  - Require authentication
  - Apply per-intent dials (identity_level, location_granularity) — use profile defaults if not specified
  - Validate required fields: item, mode, area
  - Set status=`waiting`, expires_at=now()+24h
  - Trigger async broadcast to eligible brands
- Create serializer with validation

**Acceptance Criteria:**
- [ ] POST with valid fields returns 201 with signal object
- [ ] Missing required fields returns 400
- [ ] Per-intent dials default to profile defaults when not specified
- [ ] Signal is created with status=`waiting` and 24h expiry
- [ ] Blocked brands are excluded from broadcast (verified in integration test)
- [ ] No cart/checkout step in the flow

---

#### Task 2.1.2: Signal Broadcast to Eligible Brands

**Description:** Implement the async task that broadcasts a signal to all brands whose catalog matches on item, spec, condition, mode, and area.

**Subtasks:**
- Create Celery task `broadcast_signal_to_brands(signal_id)`:
  - Load the signal
  - Query `SellerListing` records matching on: item category, spec attributes, condition, supported modes, coverage area (geo query)
  - Exclude brands blocked by this consumer (`ConsumerBlock.objects.filter(consumer=signal.consumer)`)
  - Exclude listings that are out-of-stock
  - For each matched brand: create a `SignalMatch` record and push a real-time notification
- Use PostGIS for geo matching (signal area intersects brand coverage)
- Batch database queries for performance

**Acceptance Criteria:**
- [ ] Only brands with exact-matching catalog entries receive the signal
- [ ] Blocked brands are excluded
- [ ] Out-of-stock listings are excluded
- [ ] Signal reaches matched brands within 3 seconds of creation
- [ ] A signal with no eligible brands still creates successfully (status=waiting)
- [ ] Brand sees only the identity/location permitted by the signal's dials

---

#### Task 2.1.3: Signal List & Status API

**Description:** Create endpoint for consumers to view their active signals with real-time status.

**Subtasks:**
- Create `GET /api/v1/signals/` — list consumer's signals (paginated)
- Include current status, offer count, time remaining
- Create `GET /api/v1/signals/{id}/` — signal detail with offers
- Add WebSocket channel `signals.{consumer_id}` for real-time status updates

**Acceptance Criteria:**
- [ ] Returns only the authenticated consumer's signals
- [ ] Status reflects real-time state (waiting → offers_received when first offer arrives)
- [ ] Offer count updates in real-time via WebSocket
- [ ] Expired signals show as expired; no new offers accepted on them

---

### 2.2 Cancel a Signal (C-SIG-03) — MVP

#### Task 2.2.1: Signal Cancellation API

**Description:** Allow consumers to cancel an active signal before accepting an offer.

**Subtasks:**
- Create `POST /api/v1/signals/{id}/cancel/`
- Validate: signal belongs to consumer, status is not `fulfilled`/`cancelled`
- If an offer has been accepted (order exists): return 409 "Cannot cancel — use order cancellation"
- Set status=`cancelled`
- Invalidate all pending offers on this signal (set offer status=`voided`)
- Notify affected brands
- Trigger real-time purge from brand dashboards

**Acceptance Criteria:**
- [ ] Active signal can be cancelled → status becomes `cancelled`
- [ ] Already-fulfilled/cancelled signal returns 409
- [ ] Signal with accepted offer returns 409 directing to order cancellation
- [ ] All pending offers are voided
- [ ] Brands are notified
- [ ] Signal disappears from brand dashboards within 2 seconds
- [ ] No reliability ding to brands from consumer cancellation

---

### 2.3 Voice Intent Input (C-SIG-06) — MVP

#### Task 2.3.1: Speech-to-Text Integration

**Description:** Create an API endpoint that accepts an audio recording and returns a transcription.

**Subtasks:**
- Create `POST /api/v1/signals/voice-transcribe/`
- Accept audio file (WAV/M4A/OGG, max 60 seconds, max 10MB)
- Send to speech-to-text service (Google Cloud Speech-to-Text or OpenAI Whisper API)
- Configure for Urdu + English (code-mixed support)
- Return transcription text + confidence score
- If confidence < 0.7, flag for consumer review

**Acceptance Criteria:**
- [ ] Audio file uploaded and transcribed within 5 seconds
- [ ] Supports English, Urdu, and mixed-language input
- [ ] Low-confidence transcriptions are flagged (confidence field in response)
- [ ] Invalid/empty audio returns 400
- [ ] File > 10MB returns 413
- [ ] Transcription result can be passed to intent parsing (Task 2.5.1)

---

### 2.4 Image Intent Input (C-SIG-07) — MVP

#### Task 2.4.1: Vision Analysis Integration

**Description:** Create an API endpoint that accepts an image and returns inferred item attributes.

**Subtasks:**
- Create `POST /api/v1/signals/image-analyze/`
- Accept image file (JPEG/PNG, max 10MB)
- Send to vision API (Google Cloud Vision or GPT-4 Vision)
- Extract: item name, category, visible attributes (color, brand, condition)
- Return structured attributes for intent parsing
- Handle ambiguous images (multiple items) with a clarification response

**Acceptance Criteria:**
- [ ] Image uploaded and analyzed within 5 seconds
- [ ] Returns structured attributes (item, category, attributes)
- [ ] Multiple items detected returns `{ "ambiguous": true, "items": [...] }`
- [ ] Unrecognizable image returns `{ "recognized": false }` with fallback suggestion
- [ ] Image is NOT stored permanently unless consumer's privacy dials permit sharing with brands

---

### 2.5 AI Intent Parsing (C-SIG-08) — MVP

#### Task 2.5.1: LLM-Based Intent Extraction

**Description:** Create a service that takes natural-language text (from typing, voice transcription, or image analysis) and extracts structured signal fields.

**Subtasks:**
- Create `IntentParsingService` class in `consumer_service/services/`
- Input: free-text string (or structured attributes from image)
- Output: `{ "item": str, "spec": dict, "condition": str, "mode": str, "area": str, "confidence": float }`
- Use LLM (GPT-4 or Gemini) with a system prompt that enforces the output schema
- Implement JSON schema validation on LLM output
- If LLM unavailable (timeout/error): return `{ "fallback": true }` — frontend shows manual form
- If any field has low confidence: leave it null (consumer fills in)

**Acceptance Criteria:**
- [ ] "I want a pepperoni pizza delivered to DHA" → `{ "item": "pepperoni pizza", "mode": "delivery", "area": "DHA", "confidence": 0.95 }`
- [ ] Nonsense input returns `{ "fallback": true }` — never broadcasts garbage
- [ ] LLM timeout (>10s) returns fallback response
- [ ] Malformed LLM output treated as unavailable
- [ ] Consumer ALWAYS confirms parsed result before broadcast (enforced at API level — parsed signal is a draft until submitted)

---

## WP4: Offers

---

### 4.1 Best-Match Ranked Offers (C-OFF-01) — MVP

#### Task 4.1.1: Offer Relevance Score Computation

**Description:** Implement the best-match relevance score that ranks offers by reliability → fit → price → speed.

**Subtasks:**
- Create `OfferRankingService` in `common/services/`
- Input: list of offers for a signal
- For each offer, compute composite score:
  - `reliability_score` (0-100): from brand's platform-computed reliability (95%+=100, 85%+=70, New=40)
  - `fit_score` (0-100): semantic match between signal spec and offer catalog listing attributes
  - `price_score` (0-100): inverse normalized price (cheaper = higher, but not leading factor)
  - `speed_score` (0-100): inverse normalized ETA
- Weighted formula: `total = reliability*0.40 + fit*0.30 + price*0.15 + speed*0.15`
- Apply modest favorite boost: `total += 5` if brand is favorited (capped, never overrides a genuinely better offer)
- Sort descending by total score
- Deterministic tie-breaker: `offer.created_at` (earlier = higher)

**Acceptance Criteria:**
- [ ] Offers are ranked with reliability leading (a 95% reliable brand beats a cheaper but 80% reliable one)
- [ ] Favorite boost is ≤5 points and never lifts a mediocre offer above a genuinely better one
- [ ] Ordering is never cheapest-first
- [ ] Tie-breaker is deterministic (stable sort across refreshes)
- [ ] New sellers (no reliability history) get a neutral 40/100 reliability score, not 0

---

#### Task 4.1.2: Real-Time Offer Insertion

**Description:** When a new offer arrives, insert it at the correct rank position and push an update to the consumer.

**Subtasks:**
- On new offer creation: compute its relevance score
- Find insertion position in the consumer's current ranked list
- Push WebSocket event to `offers.{signal_id}` channel with:
  - `{ "type": "new_offer", "offer": {...}, "position": N }`
- Update signal status to `offers_received` if this is the first offer
- Update offer count

**Acceptance Criteria:**
- [ ] New offer appears at correct rank position within 2 seconds of creation
- [ ] Consumer does not need to refresh
- [ ] Signal status updates from `waiting` to `offers_received` on first offer
- [ ] Offer count increments in real-time

---

### 4.3 One-Tap Accept (C-OFF-03) — MVP

#### Task 4.3.1: Offer Accept API

**Description:** Create the endpoint that accepts an offer with a single action — no cart, no checkout, no address entry.

**Subtasks:**
- Create `POST /api/v1/offers/{id}/accept/`
- Validate:
  - Offer belongs to a signal owned by this consumer
  - Offer is still active (not expired/withdrawn/passed)
  - Signal is still active (not expired/cancelled/fulfilled)
  - No other offer on this signal has been accepted
- If amount > consumer's biometric_threshold: require `biometric_verified=true` in request body
- If consumer has no payment method: return 402 with inline payment collection flow reference
- Execute:
  - Create `Order` record (consumer, brand, offer, signal, mode, status=confirmed)
  - Charge escrow (authorize/capture per mode):
    - Food/physical/services: capture immediately
    - Dine-in: pre-authorize estimated amount
  - Set signal status=`fulfilled`
  - Set all other offers on this signal to status=`terminated`
  - Trigger progressive identity reveal (only what fulfilment requires)
  - Notify brand of accepted offer
- Return 201 with order object

**Acceptance Criteria:**
- [ ] Single POST creates the order — no intermediate steps
- [ ] Escrow is charged from consumer's default payment method
- [ ] All competing offers are terminated
- [ ] Signal is marked fulfilled
- [ ] Brand is notified in real-time
- [ ] Biometric check blocks accept if amount > threshold and `biometric_verified` is false/missing
- [ ] Race condition: two near-simultaneous accepts → only first succeeds (DB-level locking)
- [ ] No cart, no checkout page, no address entry in this flow
- [ ] Payment authorization failure returns 402 without creating the order

---

## WP7: Disputes & Buyer Protection

---

### 7.1 Report an Issue (C-DIS-01) — MVP

#### Task 7.1.1: Dispute Creation API

**Description:** Allow consumers to open a dispute on a completed or in-progress order.

**Subtasks:**
- Create `Dispute` model:
  - `order` (FK to Order)
  - `consumer` (FK to ConsumerAccount)
  - `reason` (CharField, choices: not_as_described/damaged/not_received/late)
  - `description` (TextField, optional)
  - `status` (CharField: open/evidence_pending/under_review/resolved)
  - `resolution` (CharField, nullable: full_refund/partial_refund/denied)
  - `created_at`, `resolved_at`
- Create `POST /api/v1/disputes/`
  - Require: `order_id`, `reason`
  - Validate: order belongs to consumer, order is in a disputable state
  - On creation:
    - Set dispute status=`open`
    - Hold escrow (prevent release to brand)
    - Suspend per-mode auto-release timer
    - Notify brand of dispute
- Return 201 with dispute object

**Acceptance Criteria:**
- [ ] Dispute created successfully with valid order + reason
- [ ] Escrow is held (cannot release to brand while dispute is open)
- [ ] Auto-release backstop is suspended
- [ ] Brand receives notification of the dispute
- [ ] Cannot open a second dispute on the same order (409)
- [ ] Cannot dispute an order that isn't theirs (403)
- [ ] Vaulted orders: dispute actions remain inside vault context

---

## WP9: Payments

---

### 9.1 Add Payment Inline at First Accept (C-PAY-01) — MVP

#### Task 9.1.1: Payment Method Collection API

**Description:** Create endpoints for managing payment methods (card via Safepay/Stripe, JazzCash, EasyPaisa).

**Subtasks:**
- Create `PaymentMethod` model:
  - `consumer` (FK to ConsumerAccount)
  - `type` (CharField: card/jazzcash/easypaisa)
  - `provider_token` (CharField — tokenized reference, never raw card data)
  - `last_four` (CharField, for display)
  - `is_default` (BooleanField)
  - `created_at`
- Create `POST /api/v1/payment-methods/` — add a new method
  - For cards: integrate with Safepay/Stripe tokenization (client-side token → server stores token)
  - For JazzCash/EasyPaisa: store wallet identifier
  - Set as default if it's the first method
- Create `GET /api/v1/payment-methods/` — list consumer's methods
- Create `DELETE /api/v1/payment-methods/{id}/` — remove a method
- Create `PATCH /api/v1/payment-methods/{id}/default/` — set as default
- NO Apple Pay support

**Acceptance Criteria:**
- [ ] Card tokenization works via Safepay/Stripe (no raw card numbers stored)
- [ ] JazzCash and EasyPaisa wallet identifiers stored
- [ ] First method is automatically set as default
- [ ] Deleting the default method prompts for a new default (or warns)
- [ ] No Apple Pay option available
- [ ] Payment methods are scoped to the authenticated consumer only

---

---

## WP5: Orders & Tracking

---

### 5.1 Real-Time Order Status (C-ORD-01) — MVP

#### Task 5.1.1: Order Status Tracking API

**Description:** Create the consumer-facing order tracking view with real-time status updates.

**Subtasks:**
- Create `GET /api/v1/consumer/orders/` — list consumer's orders (paginated, filterable by status)
- Create `GET /api/v1/consumer/orders/{order_id}/` — full order detail
  - Returns: order_id, brand (name, logo), items, mode, status, escrow_state, confirmation_tier, ETA, tracking
  - Status vocabulary adapts per mode:
    - Food: Confirmed → Preparing → Ready → Collected/Delivered
    - Delivery: Confirmed → Preparing → Shipped → In Transit → Delivered
    - Pickup: Confirmed → Ready → Collected
    - Dine-in: Confirmed → Arrived → Open Tab → Closing → Complete
- WebSocket channel `consumer_orders.{consumer_id}` for real-time status pushes
- Vaulted orders EXCLUDED from all non-vault surfaces (list, home, notifications)
- Return `collection_code` for pickup orders (consumer needs to show it)

**Acceptance Criteria:**
- [ ] Consumer sees all their orders with current status
- [ ] Real-time updates via WebSocket on every status change
- [ ] Mode-appropriate vocabulary (food ≠ delivery ≠ pickup ≠ dine-in)
- [ ] Vaulted orders excluded from ordinary lists
- [ ] Collection code shown for pickup orders
- [ ] ETA shown where available (from brand's eta_minutes or courier tracking)

---

### 5.2 Pickup Collection Code (C-ORD-02) — MVP

#### Task 5.2.1: Collection Code Generation & Display

**Description:** Generate a single-use collection code for pickup orders that consumers show to staff for escrow release.

**Subtasks:**
- On order creation (mode=pickup): generate a unique collection code
  - Format: 6-digit numeric or short alphanumeric (e.g., "483921")
  - Store: `Order.collection_code` (CharField, unique per order)
  - Single-use: once scanned, cannot be re-scanned
- Display in `GET /api/v1/consumer/orders/{order_id}/`:
  - When status=ready: show collection code prominently
  - Before ready: show "Code available when order is ready"
- Vault-awareness: if order is vaulted, code only visible when vault is unlocked
- On successful code scan by staff (BS-ORD-03): escrow releases, order status → collected

**Acceptance Criteria:**
- [ ] Unique code generated per pickup order
- [ ] Code shown to consumer only when order status = ready
- [ ] Single-use (cannot be re-scanned)
- [ ] Valid code scan releases escrow
- [ ] Invalid/expired code rejected
- [ ] Vaulted order's code hidden unless vault unlocked

---

### 5.3 Layered Delivery Confirmation (C-ORD-03) — MVP

#### Task 5.3.1: Four-Tier Confirmation Hierarchy

**Description:** Implement the four-tier delivery confirmation system where the consumer has ultimate authority over delivery confirmation.

**Subtasks:**
- Create `POST /api/v1/consumer/orders/{order_id}/confirm-delivery/`
  - Body: `{ "confirmation": "on_time"|"late"|"not_received" }`
  - **Tier 1 — Consumer one-tap confirm**: highest authority
    - on_time/late → release escrow immediately, record `delivery_confirmed_by=consumer`
    - not_received → hold escrow, auto-open dispute
  - Overrides any lower tier (brand/courier cannot contradict consumer)
- **Tier 2 — Brand rider code entry** (staff with rider attribute enters buyer's code):
  - Implemented in BS-ORD-03 (brand staff side)
  - Releases escrow, records `delivery_confirmed_by=rider`
  - Consumer can still dispute within 72h
- **Tier 3 — Third-party proof** (courier tracking shows "delivered"):
  - Does NOT release escrow
  - Starts the backstop clock only
  - Records `delivery_evidence=third_party`
- **Tier 4 — Auto-release backstop**:
  - Physical goods: release at MIN(72h after any confirmation, 8 days post-dispatch)
  - If no confirmation at all: 8 days post-dispatch
  - Disputed order: backstop SUSPENDED
- Store `delivery_confirmed_by` on every order: consumer/rider/third_party/backstop/none_yet
- Pre-release reminder: notify consumer 24h before backstop fires ("Confirm your delivery or it'll auto-release in 24h")

**Acceptance Criteria:**
- [ ] Consumer confirm (Tier 1) overrides all others and releases immediately
- [ ] Rider code (Tier 2) releases but consumer can still dispute within 72h
- [ ] Third-party tracking (Tier 3) starts clock but NEVER directly releases
- [ ] Backstop (Tier 4) auto-releases after configured time
- [ ] Disputed order: ALL auto-release suspended
- [ ] Pre-release reminder sent 24h before backstop
- [ ] `delivery_confirmed_by` field always records which tier released
- [ ] Brand cannot self-release for delivery mode (no path exists)

---

### 5.4 Cancel Order (C-ORD-05) — MVP

#### Task 5.4.1: Consumer Order Cancellation API

**Description:** Allow consumer to cancel an order within the mode-dependent cancellation window.

**Subtasks:**
- Create `POST /api/v1/consumer/orders/{order_id}/cancel/`
- Cancellation window logic by mode:
  - Food: within 2 minutes of order creation (before preparation starts)
  - Delivery/physical: within 30 minutes of creation (before shipping)
  - Pickup: within 5 minutes of creation
  - Dine-in: NEVER cancellable once tab is open (only close)
- If within window:
  - Set order status = `cancelled`
  - Reverse escrow (full refund to consumer)
  - Notify brand of cancellation
  - No reliability ding to brand (consumer-initiated)
- If outside window:
  - Return 409 "Cancellation window has passed — contact support"

**Acceptance Criteria:**
- [ ] Cancellation within window: full refund, order cancelled
- [ ] Cancellation outside window: blocked (409)
- [ ] Escrow reversed on successful cancellation
- [ ] Brand notified but NOT penalized
- [ ] Mode-specific windows enforced correctly
- [ ] Dine-in with open tab: cancellation blocked entirely

---

## WP6: Dine-In Open Tab

---

### 6.1 Pre-Authorization & Arrival OTP (C-DIN-01) — MVP

#### Task 6.1.1: Pre-Auth and OTP Generation

**Description:** When consumer accepts a dine-in offer, pre-authorize an estimated amount and generate an arrival OTP.

**Subtasks:**
- On offer accept (mode=dine_in):
  - Pre-authorize (NOT capture) estimated amount + 20% buffer against consumer's payment method
  - If pre-auth fails: return 402 "Payment authorization failed — cannot proceed"
  - Generate arrival OTP: 6-digit code, valid for 2 hours
  - Store: `Order.arrival_otp`, `Order.otp_expires_at`
  - Order status = `confirmed` (not `arrived` until OTP entered by staff)
- Display OTP to consumer: `GET /api/v1/consumer/orders/{order_id}/` includes `arrival_otp` when mode=dine_in
- No-show handling: if OTP never entered within 2h → void pre-auth, mark as no-show
- Vault-awareness: if order is vaulted, OTP visible only with vault unlocked

**Acceptance Criteria:**
- [ ] Pre-authorization (not capture) on dine-in offer accept
- [ ] Buffer included (estimated + 20%)
- [ ] Failed pre-auth blocks the order (402, no order created)
- [ ] Arrival OTP generated and shown to consumer
- [ ] OTP valid for 2 hours
- [ ] No-show: OTP never entered → void pre-auth, no charge
- [ ] Vaulted orders: OTP hidden unless vault unlocked

---

### 6.2 Live Open Tab (C-DIN-02) — MVP

#### Task 6.2.1: Consumer Live Tab View

**Description:** Show the consumer their running tab total in real-time with flag-item capability.

**Subtasks:**
- After arrival OTP is entered (by staff): order status → `arrived`, tab opens
- Create `GET /api/v1/consumer/orders/{order_id}/tab/`
  - Returns: line_items array, running_total_cents, flagged_items, pre_auth_remaining
  - Real-time push via WebSocket when staff adds items
- Consumer can flag items: `POST /api/v1/consumer/orders/{order_id}/tab/flag-item/`
  - Body: `{ "line_item_id": str, "reason": str }`
  - Flagged amount held out of final capture
  - Staff sees flagged items in real-time
- Re-authorization: if running total approaches pre-auth amount:
  - Auto-trigger incremental pre-auth (consumer notified)
  - If re-auth fails: new items blocked until resolved
- Consumer CANNOT cancel once tab is open (only close)

**Acceptance Criteria:**
- [ ] Consumer sees live running total updated in real-time
- [ ] Can flag individual items (disputed amount held out of capture)
- [ ] Re-authorization triggered when tab approaches limit
- [ ] Failed re-auth blocks new additions
- [ ] Cancellation not possible with open tab
- [ ] Vault stripping: if vaulted, tab details hidden outside vault

---

### 6.3 Close & Settle Tab (C-DIN-03) — MVP

#### Task 6.3.1: Consumer Tab Closure View

**Description:** Show the consumer the final settlement process and split-tender recording.

**Subtasks:**
- Staff closes the tab (BS-ORD-08) → consumer sees:
  - Final total (minus flagged items)
  - Settlement breakdown (how it was paid: Pulse balance, cash supplement, card in-person)
  - Flagged item resolution (refunded or disputed)
- If consumer paid cash/card in-person supplement:
  - Staff confirms settlement → hold released
  - Consumer sees "Payment complete" status
- Auto-close safety net:
  - If tab open > 2 hours without staff closure: system auto-captures running total minus flagged items
  - Consumer notified: "Your tab was auto-closed after 2 hours"
- Final capture: amount = total minus flagged
- Remaining pre-auth hold released

**Acceptance Criteria:**
- [ ] Consumer sees final amount and settlement breakdown
- [ ] Flagged items excluded from capture
- [ ] Staff settlement confirmation required for hold release
- [ ] Auto-close at ~2h captures correctly
- [ ] Remaining pre-auth hold released after settlement
- [ ] Split-tender (multiple payment types) supported and visible

---

## WP8: Reviews & Reputation

---

### 8.1 Rate & Review Product/Item (C-REV-01) — MVP

#### Task 8.1.1: Product/Item Review API

**Description:** Allow consumers to rate and review products/items after order completion (verified buyer only).

**Subtasks:**
- Create `Review` model:
  - `consumer` (FK), `order` (FK), `review_target_type` (product/seller)
  - `target_id` (the canonical_product_id or seller_listing_id or brand_id)
  - `rating` (IntegerField 1-5), `text` (TextField, max 1000 chars)
  - `is_verified_buyer` (BooleanField, always True for consumer-submitted)
  - `created_at`, `updated_at`
- Create `POST /api/v1/consumer/reviews/`
  - Body: `{ "order_id": str, "review_target_type": "product", "target_id": str, "rating": int, "text": str }`
  - Validate: order belongs to consumer, order is completed, no existing product review for this order
  - `is_verified_buyer` = True (only completed-order buyers can review)
- Target-aware aggregation:
  - Retail/electronics: aggregate at CanonicalProduct level (all sellers' reviews combined)
  - Food/services: aggregate at SellerListing level (brand-specific)
- Rating ALWAYS displayed with count (never rating without count)
- Create `GET /api/v1/consumer/reviews/` — consumer's own reviews

**Acceptance Criteria:**
- [ ] Only completed-order buyers can submit reviews
- [ ] Rating 1-5 with optional text
- [ ] One product review per order (duplicate blocked)
- [ ] Target-aware aggregation (canonical for retail, brand-owned for food)
- [ ] Rating always with count displayed publicly
- [ ] Consumer can view their own past reviews
- [ ] Reviews cannot be edited/deleted by brand (only flagged)

---

### 8.2 Rate & Review Seller (C-REV-04) — MVP

#### Task 8.2.1: Seller Review API

**Description:** Allow consumers to rate and review the seller (brand) separately from the product.

**Subtasks:**
- Same `Review` model with `review_target_type = seller` and `target_id = brand_id`
- Create: same endpoint, different target_type
- Validate: one seller review per order (separate from product review — two reviews possible per order)
- Seller reviews aggregate at brand level (not product level)
- Feed into: brand's public rating display (distinct from platform-computed reliability)

**Acceptance Criteria:**
- [ ] Two reviews per order: one for product/item, one for seller/brand
- [ ] Seller reviews aggregate at brand level
- [ ] Distinct from reliability score (public rating ≠ platform reliability)
- [ ] Both rating types shown with count
- [ ] Only verified buyers can submit

---

## WP10: Notifications

---

### 10.1 Push Notifications (C-NOT-01) — MVP

#### Task 10.1.1: Consumer Push Notification System

**Description:** Send push notifications to consumers for key events with privacy enforcement.

**Subtasks:**
- Integrate FCM (Firebase Cloud Messaging) for mobile push + web push
- Events that trigger push:
  - New offer on active signal
  - Offer expiring soon (5 min warning)
  - Order status change
  - Dispute resolution
  - Signal expired (no offers received)
- Privacy enforcement per notification:
  - If consumer has `discreet_mode=true`: strip item/brand name ("You have a new notification")
  - If the order/signal is vaulted: suppress notification entirely (unconditional)
  - Frequency caps respected (max N per day from marketing-type, transactional exempt)
- Deep-link: each notification links to the relevant screen
- Consumer can mute notification types in settings

**Acceptance Criteria:**
- [ ] Push notifications delivered within 5 seconds of event
- [ ] Discreet mode strips identifying content
- [ ] Vaulted items suppress notifications entirely
- [ ] Frequency caps prevent notification spam
- [ ] Deep-link to relevant screen in app
- [ ] Consumer can mute specific notification types
- [ ] Transactional/safety notifications always delivered (exempt from caps)

---

### 10.2 Per-Brand Marketing Opt-In (C-PRI-02) — FF

#### Task 10.2.1: Brand Marketing Consent Management

**Description:** Allow consumers to opt in/out of marketing communications from specific brands.

**Subtasks:**
- Create `BrandMarketingConsent` model:
  - `consumer` (FK), `brand` (FK), `status` (opted_in/opted_out), `updated_at`
- Create `POST /api/v1/consumer/marketing-consent/`
  - Body: `{ "brand_id": str, "status": "opted_in"|"opted_out" }`
- One-tap unsubscribe from any brand marketing notification
- Block a brand (C-OFF-09) = marketing ceases automatically
- Transactional messages (order updates, dispute info) are ALWAYS delivered regardless of consent
- Opt-in does NOT equal "Favorite" (separate relationship)

**Acceptance Criteria:**
- [ ] Consumer can opt in/out of marketing from each brand independently
- [ ] Block = marketing ceases
- [ ] Transactional messages always delivered regardless
- [ ] One-tap unsubscribe in notification
- [ ] Opt-in ≠ Favorite (independent models)
- [ ] Brand cannot override opt-out

---

## Cross-Cutting Technical Requirements

### Authentication
- All consumer endpoints require valid JWT in `Authorization: Bearer {token}` header
- Expired tokens return 401
- Organization scoping: N/A for consumer (they own their own data)

### Error Response Format
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable message",
    "fields": { "field_name": ["Error detail"] }
  }
}
```

### Real-Time Updates
- WebSocket channels for: signal status, offer arrivals, order status
- Fallback: SSE for clients that can't maintain WebSocket
- Reconnection reconciles to server state (no missed/duplicate events)

### Privacy Enforcement
- Every API response respects per-intent dials
- Vault items excluded from all non-vault surfaces
- PII never leaked in notifications when discreet mode or vault applies
