# WBS — Super Admin / Config (Developer Detail)

**Role Code:** `pa_superadmin`
**Phase:** MVP (core), FF (messaging caps)

---

## WP1: Role Scope & Separation of Duties

---

### 1.1 Config/Provisioning Only (SA-SCOPE-01) — MVP

#### Task 1.1.1: Super Admin RBAC Configuration

**Description:** Define the pa_superadmin role that owns configuration and provisioning but is structurally barred from dispute mediation and money execution.

**Subtasks:**
- Define `pa_superadmin` permission group in `common/permissions_rbac.py`
- Grant: `manage_plan_config`, `manage_reliability_config`, `manage_escrow_timing`, `manage_verticals`, `manage_badges`, `provision_admins`, `manage_messaging_caps`
- DENY: `decide_disputes`, `execute_money`, `review_kyc`
- Add DB constraint: same user cannot hold `pa_superadmin` + `pa_dispute` simultaneously
- Every config endpoint requires step-up MFA (SA-SEC-02)

**Acceptance Criteria:**
- [ ] Super admin can configure plans, reliability, escrow timing, verticals, badges
- [ ] Attempting dispute mediation returns 403
- [ ] Attempting money execution (refund/release/payout) returns 403
- [ ] Co-assignment of pa_superadmin + pa_dispute blocked at provisioning time
- [ ] All config changes produce audit entries with before/after values

---

### 1.2 Fee % Is Env-Var Only (SA-SCOPE-02) — MVP

#### Task 1.2.1: Fee Percentage Protection

**Description:** Ensure PLATFORM_FEE_PERCENTAGE is sourced exclusively from environment variables and never writable via any UI or API.

**Subtasks:**
- In `common/settings/base.py`: `PLATFORM_FEE_PERCENTAGE = Decimal(os.environ.get('PLATFORM_FEE_PERCENTAGE', '0.05'))`
- NO model field, NO admin panel field, NO API endpoint that writes this value
- Create middleware or view decorator: if any request body contains `platform_fee_percentage` → reject with 400 + raise P1 alert
- Admin UI: display current fee as read-only text sourced from settings
- Audit: fee value recorded at deploy time via a startup hook

**Acceptance Criteria:**
- [ ] No DB row stores the fee percentage
- [ ] No API endpoint accepts fee percentage as a writable field
- [ ] Attempting to POST/PATCH fee via any path raises a P1 security alert
- [ ] Admin UI shows fee as read-only
- [ ] Fee change requires a new deployment (P1 change-controlled)

---

### 1.3 Append-Only Audit for All Config (SA-SCOPE-03) — MVP

#### Task 1.3.1: Config Change Audit Middleware

**Description:** Automatically capture before/after values for every configuration change made by a super admin.

**Subtasks:**
- Create `ConfigAuditMiddleware` or use Django signals on config models
- On any config model save(): capture `old_value`, `new_value`, `changed_by`, `timestamp`, `reason`
- Store in `AuditLog` table (append-only, no UPDATE/DELETE permissions on this table)
- Include: plan gate changes, reliability parameter changes, escrow timing changes, vertical enables, badge criteria changes, admin provisioning
- Reason field: require a change reason on sensitive configs (reliability weights, tier boundaries)

**Acceptance Criteria:**
- [ ] Every config change produces an audit entry with before/after
- [ ] Audit entries cannot be edited or deleted (DB permissions prevent UPDATE/DELETE on audit table)
- [ ] Failed/rejected changes are also logged (with status=rejected)
- [ ] Bulk imports produce individual audit entries per logical change
- [ ] Audit entries readable by Read-Only Auditor (37) and retained 5 years (Compliance 29)

---

## WP2: Admin Provisioning & Security

---

### 2.1 Least-Privilege Provisioning (SA-SEC-01) — MVP

#### Task 2.1.1: Internal Admin Account Management API

**Description:** Create endpoints for provisioning internal staff accounts with scoped roles.

**Subtasks:**
- Create `POST /api/v1/admin/accounts/` — provision a new internal account
  - Body: `{ "email": str, "roles": ["pa_moderation", "pa_verification", ...], "mfa_required": true }`
  - Validate: no incompatible role combinations (dispute + finance, dispute + scoring)
  - Create account in `pending_mfa_setup` state
- Create `PATCH /api/v1/admin/accounts/{id}/roles/` — modify roles
  - Validate incompatible combinations on change
  - Effective immediately on next request
- Create `DELETE /api/v1/admin/accounts/{id}/` — deprovision
  - Immediately terminate all active sessions
  - Reassign in-flight work before completion
  - Set account status=deprovisioned
- Create `GET /api/v1/admin/accounts/` — list all internal accounts with roles
- Incompatible role pairs (enforced):
  - `pa_dispute` + `finance_ops` (same dispute)
  - `pa_superadmin` + `pa_dispute`
  - `pa_fraud` + resolution roles

**Acceptance Criteria:**
- [ ] Accounts provisioned with one or more scoped roles
- [ ] Incompatible role combinations rejected at provisioning (400 with explanation)
- [ ] Deprovisioned accounts have sessions terminated within 1 second
- [ ] No self-escalation (admin cannot add roles to their own account)
- [ ] Every provisioning action audit-logged
- [ ] Temporary elevated access: `expires_at` field that auto-revokes on expiry

---

### 2.2 Mandatory MFA (SA-SEC-02) — MVP

#### Task 2.2.1: MFA Enforcement Layer

**Description:** Enforce 2FA on every admin login and step-up re-authentication on sensitive actions.

**Subtasks:**
- Create `AdminMFAMiddleware`:
  - On login: require TOTP code after password verification
  - Issue session with `mfa_verified=true`, `mfa_verified_at=timestamp`
- Step-up re-auth for sensitive actions:
  - Define sensitive actions: reliability config, plan gates, provisioning, break-glass
  - If `mfa_verified_at` > 15 minutes ago → require fresh TOTP verification
  - Store step-up result in session for 15-minute window
- Account lockout: after 5 failed MFA attempts → lock account, alert operators
- MFA cannot be disabled by the account holder (only by another super admin)
- MFA reset flow: requires another super admin's approval + audit log entry

**Acceptance Criteria:**
- [ ] Login without MFA returns 401 "MFA required"
- [ ] Sensitive actions without fresh step-up return 403 "Re-authentication required"
- [ ] 5 failed attempts → account locked + operator alerted
- [ ] Account cannot disable its own MFA
- [ ] MFA reset requires another admin's approval and is audited
- [ ] Step-up window is 15 minutes (configurable)

---

### 2.3 Break-Glass (SA-SEC-03) — MVP

#### Task 2.3.1: Break-Glass Access System

**Description:** Implement time-boxed emergency elevated access with heavy auditing and auto-revocation.

**Subtasks:**
- Create `BreakGlassSession` model:
  - `admin` (FK), `justification` (TextField), `incident_id` (FK to incident)
  - `granted_at`, `expires_at`, `revoked_at` (nullable)
  - `elevated_permissions` (JSONField — what extra access was granted)
  - `status` (active/expired/revoked)
- Create `POST /api/v1/admin/break-glass/invoke/`
  - Body: `{ "justification": str, "incident_id": str, "duration_minutes": int (max 120) }`
  - Requires step-up MFA
  - Creates session, alerts ALL other super admins in real-time
  - Grants temporary elevated permissions (e.g., view all config, reset accounts)
  - DOES NOT grant: dispute decisions, money execution, fee changes
- Auto-revoke on expiry (Celery delayed task)
- Create `POST /api/v1/admin/break-glass/{session_id}/revoke/` — early revocation
- All actions during break-glass tagged with `break_glass_session_id` in audit log

**Acceptance Criteria:**
- [ ] Break-glass requires justification + incident reference
- [ ] Real-time alert to all operators when invoked
- [ ] Auto-expires after configured duration (max 2 hours)
- [ ] Cannot bypass separation of duties (no disputes, no money)
- [ ] Every action during session tagged with the break-glass reference
- [ ] Unused break-glass still audited and auto-expired

---

## WP3: Plan & Fee Config

---

### 3.1 Plan Tiers & Feature Gates (SA-PLAN-01) — MVP

#### Task 3.1.1: Plan Configuration CRUD

**Description:** Create the admin interface for managing plan tiers and their feature entitlements.

**Subtasks:**
- Create `PlanTier` model:
  - `name` (Basic/Grow/Advanced/Plus)
  - `monthly_price_cents` (0 for Basic)
  - `transaction_fee_percent` (Decimal, inversely tiered ~2.5-5%)
  - `features` (JSONField: `{ "offer_automation": false, "support_tier": "standard", "roles_limit": "limited" }`)
- Create `GET /api/v1/admin/plans/` — list all plan configs
- Create `PATCH /api/v1/admin/plans/{plan_id}/` — update features/pricing
- Feature gate enforcement:
  - `OfferAutomation`: only Grow/Advanced/Plus (NEVER Basic)
  - `offer_sending`: ALWAYS free on every plan (this is NOT configurable — hardcoded true)
  - `support_tier`: Standard (Basic/Grow), Priority (Advanced), Priority+ (Plus)
- On gate change: apply to all brands on that plan immediately
- Requires step-up MFA + change reason

**Acceptance Criteria:**
- [ ] Four plans configurable: Basic, Grow, Advanced, Plus
- [ ] OfferAutomation gated to Grow+ and cannot be enabled on Basic
- [ ] Offer sending is hardcoded free — no config can charge for it
- [ ] Gate changes apply immediately to affected brands
- [ ] Transaction fee % is NOT the platform fee (this is the brand's per-order cut)
- [ ] Step-up MFA + reason required for changes
- [ ] Audit log captures before/after for every change

---

### 3.2 Founding Window (SA-PLAN-02) — MVP

#### Task 3.2.1: Founding Window Configuration

**Description:** Manage the time-bounded founding window that grants free automation to eligible brands.

**Subtasks:**
- Create `FoundingWindow` model:
  - `start_date`, `end_date`, `eligible_brand_ids` (ArrayField or M2M)
  - `automation_granted` (BooleanField)
  - `status` (active/expired)
- Create `PATCH /api/v1/admin/founding-window/` — update window parameters
- On window start: eligible brands get automation regardless of plan
- On window expiry (Celery scheduled task):
  - Set status=expired
  - For each eligible brand on Basic: deactivate their automation rules
  - For each eligible brand on Grow+: automation continues (plan covers it)
  - Notify affected brands of the reversion
- Reversion must NOT break in-flight auto-offers (complete pending, stop new ones)

**Acceptance Criteria:**
- [ ] Eligible brands get free automation during the window
- [ ] Window expiry reverts Basic brands to no-automation state
- [ ] Grow+ brands continue with automation (plan covers it)
- [ ] In-flight auto-offers at expiry moment complete (not killed mid-send)
- [ ] Brand notified when window expires
- [ ] Offer sending remains free regardless (founding window ≠ offer charging)

---

## WP4: Escrow Timing Config

---

### 4.1 Per-Mode Release Timing (SA-ESC-01) — MVP

#### Task 4.1.1: Escrow Timing Configuration API

**Description:** Create the admin interface for configuring per-mode escrow release timing rules.

**Subtasks:**
- Create `EscrowTimingConfig` model:
  - `mode` (food/dine_in/physical/services/pickup)
  - `release_trigger` (fulfilment_handover/tab_close/delivery_confirmation/time_after_completion/code_scan)
  - `backstop_hours` (IntegerField — for time-based backstops)
  - `backstop_days_post_dispatch` (IntegerField — 8-day limb for physical)
  - `dispute_suspends_release` (BooleanField, always true)
- Create `GET /api/v1/admin/escrow-timing/` — list all mode configs
- Create `PATCH /api/v1/admin/escrow-timing/{mode}/` — update timing for a mode
- Validation:
  - Cannot remove four-tier hierarchy for delivery (hardcoded enforcement)
  - Cannot set dispute_suspends_release to false
  - backstop_hours must be > 0
- Changes apply to NEW orders only (not retroactively to in-flight orders)

**Acceptance Criteria:**
- [ ] Each mode has its own configurable timing
- [ ] Food: release on fulfilment/handover (not acceptance)
- [ ] Physical: backstop = MIN(backstop_hours after confirmed, backstop_days_post_dispatch)
- [ ] Delivery: four-tier hierarchy ALWAYS enforced regardless of config
- [ ] Disputes ALWAYS suspend release (not configurable to false)
- [ ] Changes apply to new orders only
- [ ] Step-up MFA + reason required; audit logged

---

## WP5: Reliability & Badge Config

---

### 5.1 Reliability Scoring Parameters (SA-REL-01) — MVP

#### Task 5.1.1: Reliability Weight Configuration

**Description:** Allow super admin to tune reliability scoring component weights and recency decay.

**Subtasks:**
- Create `ReliabilityConfig` model (singleton or versioned):
  - `weight_fulfilled` (Decimal, default 0.25)
  - `weight_on_time` (Decimal, default 0.20)
  - `weight_as_described` (Decimal, default 0.20)
  - `weight_offer_honor` (Decimal, default 0.15)
  - `weight_signal_response` (Decimal, default 0.10)
  - `weight_inverse_dispute` (Decimal, default 0.10)
  - `recency_window_days` (IntegerField, default 90)
  - `confidence_threshold` (IntegerField — min data points for non-"New" tier, default 10)
- Create `GET /api/v1/admin/reliability-config/` — current config
- Create `PATCH /api/v1/admin/reliability-config/` — update
- Validation: all weights must sum to 1.0; recency_window > 0
- Impact preview: before applying, show projected score shifts for top/bottom 10 brands
- Make config visible (read-only) to Dispute Mediator role as context

**Acceptance Criteria:**
- [ ] Weights configurable; must sum to 1.0 (validated)
- [ ] Recency window configurable (default 90 days)
- [ ] Confidence threshold configurable (brands below threshold = "New" tier)
- [ ] Impact preview shows projected changes before commit
- [ ] Dispute Mediator can READ current weights (context for decisions)
- [ ] Super admin CANNOT decide disputes (even knowing the scoring)
- [ ] Distinct from public star rating (never conflated)
- [ ] Step-up MFA + reason required; audit logged with before/after

---

### 5.2 Tier Boundaries (SA-REL-02) — MVP

#### Task 5.2.1: Tier Boundary Configuration

**Description:** Configure the score thresholds that define reliability tiers.

**Subtasks:**
- Add to `ReliabilityConfig`:
  - `tier_highly_reliable_min` (Decimal, default 0.95)
  - `tier_reliable_min` (Decimal, default 0.85)
  - (Below 0.85 or insufficient data = "New")
- Create `PATCH /api/v1/admin/reliability-config/tiers/`
- Validation: highly_reliable > reliable > 0
- On boundary change: brands may shift tiers — log the count of affected brands

**Acceptance Criteria:**
- [ ] Tier boundaries configurable (defaults: 95%+, 85%+, New)
- [ ] Boundary change logged with count of brands that shifted
- [ ] Score exactly on boundary: use >= (inclusive)
- [ ] "New" tier for insufficient data regardless of computed score
- [ ] Tier display updates immediately across platform

---

### 5.3 Badge Criteria (SA-REL-03) — MVP

#### Task 5.3.1: Badge Criteria Configuration

**Description:** Configure the thresholds that award Best Value, Fastest, and Most Reliable badges.

**Subtasks:**
- Create `BadgeCriteria` model:
  - `badge_type` (best_value/fastest/most_reliable)
  - `metric` (avg_price_percentile / avg_response_time_percentile / reliability_score)
  - `threshold` (Decimal — e.g., top 10th percentile)
  - `min_data_points` (IntegerField — minimum qualifying events)
- Create `GET /api/v1/admin/badge-criteria/` + `PATCH`
- Badge computation (Celery periodic task):
  - For each badge type: rank all qualifying brands on the metric
  - Award badge to brands meeting the threshold
  - Remove badge from brands that no longer qualify
- Badges are NEVER purchasable (no API/UI for buying a badge)

**Acceptance Criteria:**
- [ ] Three badge types configurable independently
- [ ] Badges awarded based on platform-computed metrics only
- [ ] No purchase/self-assertion mechanism exists
- [ ] Brands losing qualification have badge removed
- [ ] At most one badge per dimension per brand
- [ ] Criteria changes audited; mass badge changes logged with count

---

## WP6: Verticals & Lifecycle

---

### 6.1 Launch Verticals (SA-VERT-01) — MVP

#### Task 6.1.1: Vertical Management API

**Description:** Configure which verticals are active and their order lifecycle definitions.

**Subtasks:**
- Create `Vertical` model:
  - `name` (food_beverage/retail_pickup/retail_ship/services/hotels/appointments)
  - `status` (active/inactive/coming_soon)
  - `order_lifecycle` (JSONField defining valid states and transitions per mode)
  - `escrow_mode_ref` (FK to EscrowTimingConfig)
- Create `GET /api/v1/admin/verticals/` + `PATCH /api/v1/admin/verticals/{id}/`
- Validation: cannot activate a vertical without a complete lifecycle + escrow config
- Launch verticals (MVP): food_beverage + retail_pickup + retail_ship = active
- FF/V2 verticals: services, hotels, appointments = inactive/coming_soon

**Acceptance Criteria:**
- [ ] food_beverage and retail are active at MVP
- [ ] Hotels/appointments remain inactive (coming_soon)
- [ ] Cannot activate a vertical without complete lifecycle config
- [ ] Order lifecycle defines valid state transitions per vertical
- [ ] Escrow timing links to per-mode config consistently

---

## WP7: Messaging Caps

---

### 7.1 Global Frequency Caps (SA-MSG-01) — FF

#### Task 7.1.1: Messaging Cap Configuration

**Description:** Configure platform-wide caps on brand-originated marketing messages to consumers.

**Subtasks:**
- Create `MessagingCapConfig` model:
  - `max_marketing_messages_per_consumer_per_day` (IntegerField, default 3)
  - `max_marketing_messages_per_consumer_per_week` (IntegerField, default 10)
  - `coalesce_burst_window_seconds` (IntegerField, default 300 — coalesce within 5 min)
  - `exempt_types` (ArrayField: ["transactional", "safety", "order_update"])
- Create `GET /api/v1/admin/messaging-caps/` + `PATCH`
- Enforcement: in the notification dispatch service, check cap before sending
- If cap exceeded: suppress or coalesce the message
- Exempt types always delivered regardless of cap

**Acceptance Criteria:**
- [ ] Marketing messages capped per consumer per day and per week
- [ ] Caps apply across ALL brands (global, not per-brand)
- [ ] Transactional/safety/order notifications are exempt
- [ ] Burst within coalesce window → merged into single notification
- [ ] Cap config audited on change
