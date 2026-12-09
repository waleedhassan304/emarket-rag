# WBS — Brand Success / Account Manager (Developer Detail)

**Role Code:** `brand_success`
**Phase:** MVP (core), FF (coaching, health)

---

## WP1: Role Scope

### 1.1 Hands-On Growth Scope (BSM-00) — MVP

#### Task 1.1.1: Brand Success RBAC

**Description:** Configure brand_success for hands-on onboarding/activation — no money, disputes, KYC, or reliability editing.

**Subtasks:**
- Define `brand_success` permission group: `onboard_brands`, `configure_catalog_on_behalf`, `configure_automation_on_behalf`, `track_activation`, `read_brand_health`
- DENY: `execute_money`, `decide_disputes`, `review_kyc`, `edit_reliability`, `moderate_content`
- Every action on a brand's behalf: requires `brand_authorization` record + logged with acting agent identity
- MFA required

**Acceptance Criteria:**
- [ ] Agent can configure catalog/coverage/automation on authorized brands
- [ ] Cannot move money, decide disputes, do KYC, or edit reliability (403)
- [ ] Actions require brand authorization record
- [ ] All actions audit-logged with agent identity
- [ ] Incompatible role combinations blocked at provisioning

---

## WP2: Hands-On Onboarding

### 2.1 Onboard Toward Gate 4 (BSM-01) — MVP

#### Task 2.1.1: Brand Onboarding on Behalf API

**Description:** Allow the agent to import catalog, declare delivery windows, and configure automation on a brand's behalf.

**Subtasks:**
- Create `POST /api/v1/brand-success/brands/{brand_id}/catalog/import/`
  - Auth: brand_success role + brand_authorization check
  - Same as brand catalog import (BO-CAT-03) but executed by the agent
  - Creates seller_listings on canonical products (exact-match backbone)
  - Records acting agent in audit log (not the brand owner)
- Create `POST /api/v1/brand-success/brands/{brand_id}/delivery-windows/`
  - Declare hours/days + coverage area on behalf of the brand
- Create `POST /api/v1/brand-success/brands/{brand_id}/automation/`
  - Only if brand is on Grow+ plan (plan gate check)
  - If brand is on Basic: return 403 "Brand's plan does not include automation"
- All endpoints: validate brand_authorization exists for this agent + brand

**Acceptance Criteria:**
- [ ] Catalog imported as seller_listings on canonical products
- [ ] Delivery windows and coverage declared correctly
- [ ] Automation setup only on Grow+ brands (Basic blocked)
- [ ] All actions attributed to acting agent (not brand owner)
- [ ] No parallel/duplicate product data created (seller_listings attach to canonical products)
- [ ] Unmapped items flagged for resolution (not silently created as orphans)

---

### 2.2 Setup Assistance (BSM-02) — MVP

#### Task 2.2.1: Ongoing Catalog/Config Assistance

**Description:** Allow ongoing edits to catalog, delivery windows, and automation on authorized brands.

**Subtasks:**
- Create `PATCH /api/v1/brand-success/brands/{brand_id}/catalog/{listing_id}/`
  - Edit listing attributes (same as admin edit but by agent on behalf)
- Create `PATCH /api/v1/brand-success/brands/{brand_id}/delivery-windows/{id}/`
  - Adjust windows/coverage
- Create `PATCH /api/v1/brand-success/brands/{brand_id}/automation/rules/{rule_id}/`
  - Adjust automation rules (only Grow+ brands)
- Plan check on every automation edit: reject if brand downgraded from Grow

**Acceptance Criteria:**
- [ ] Agent can edit catalog/windows/coverage/automation on authorized brands
- [ ] Plan downgrade (Grow → Basic) blocks automation edits
- [ ] All edits attributed to acting agent
- [ ] Catalog stays as seller_listings on canonical products (no parallel data)

---

## WP3: Activation Tracking

### 3.1 Activation Dashboard (BSM-03) — MVP

#### Task 3.1.1: Gate 4 Activation Tracking API

**Description:** Track per-brand activation status against Gate 4 criteria (real catalog + delivery windows + active automation).

**Subtasks:**
- Create `GET /api/v1/brand-success/activation-dashboard/`
  - Returns per brand in agent's book:
    - `has_real_catalog`: bool (at least N seller_listings with canonical product mapping)
    - `has_delivery_windows`: bool (at least one window declared)
    - `has_active_automation`: bool (at least one enabled rule on Grow+ plan)
    - `fully_activated`: all three true
  - Rollup: `activated_count` vs `target` (20+)
- Derived from LIVE platform data (not manually asserted)
- Agent cannot manually mark a brand as activated (no override)
- Catalog "real" = mapped to canonical products with complete required fields (not empty shells)
- Automation criterion respects plan gate (Basic brand shows "plan upgrade needed" not "unmet")

**Acceptance Criteria:**
- [ ] Dashboard shows per-brand activation status against all 3 criteria
- [ ] Rollup count shows progress toward 20+ activated brands
- [ ] Status derived from live data (not manual checkboxes)
- [ ] Cannot manually override activation status
- [ ] Basic-plan brands show "plan gate" for automation criterion (not simply "unmet")
- [ ] Catalog without canonical product mapping doesn't count as "real catalog"

---

## WP4: Coaching & Growth

### 4.1 Coach on Completeness (BSM-04) — FF

#### Task 4.1.1: Completeness Gap Surfacing

**Description:** Surface catalog/profile completeness gaps the agent can coach brands to close.

**Subtasks:**
- Create `GET /api/v1/brand-success/brands/{brand_id}/completeness-gaps/`
  - Returns: list of gaps (missing gallery, incomplete specs, no delivery window, empty coverage)
  - Each gap: description + impact_estimate ("Adding gallery images correlates with 15% more wins")
- Reliability shown as READ-ONLY context (agent cannot edit)
- Coaching notes: `POST /api/v1/brand-success/brands/{brand_id}/coaching-notes/`
  - Record guidance given (attributed to agent, not altering platform data)

**Acceptance Criteria:**
- [ ] Gaps identified from live brand data
- [ ] Impact estimates based on platform correlations
- [ ] Agent cannot edit reliability or trust scores (read-only)
- [ ] Coaching notes recorded and auditable
- [ ] Suggesting automation to a Basic-plan brand surfaces the plan gate

---

## WP5: Account Management

### 5.1 Health & Churn-Risk (BSM-05) — FF

#### Task 5.1.1: Account Health Monitoring

**Description:** Monitor brand health signals and flag churn risk for proactive intervention.

**Subtasks:**
- Create `GET /api/v1/brand-success/health/`
  - Per brand in agent's book: `activity_score` (offer frequency, automation activity), `engagement_trend` (increasing/stable/declining), `churn_risk` (low/medium/high)
- Churn risk signals:
  - Declining offer activity (30-day trend)
  - Automation disabled / rules lapsing
  - Stalled activation (partial for > 2 weeks)
- Data access: aggregate and brand-authorized data only (no consumer row PII)
- Flagged brands: surface for proactive outreach

**Acceptance Criteria:**
- [ ] Health signals computed from live platform activity
- [ ] Churn risk categorized with actionable indicators
- [ ] No consumer PII visible in health data
- [ ] Brands flagged for proactive outreach
- [ ] Issues outside scope (billing, KYC, money) → handoff (BSM-06)

---

### 5.2 Coordinate Handoffs (BSM-06) — MVP

#### Task 5.2.1: Cross-Role Handoff System

**Description:** Route issues outside scope to the correct owning role (Support, Finance, Verification).

**Subtasks:**
- Create `POST /api/v1/brand-success/handoffs/`
  - Body: `{ "brand_id": str, "target_role": "support_brand"|"finance_ops"|"pa_verification", "context": str, "urgency": "normal"|"high" }`
  - Carries brand context to receiving role
  - PII boundary respected: context doesn't include consumer PII not authorized for the target role
- Ownership transfers to receiving role; agent retains read visibility only
- Track handoff status: `GET /api/v1/brand-success/handoffs/?brand_id={id}`

**Acceptance Criteria:**
- [ ] Agent can hand off to Support (31), Finance (28), Verification (24)
- [ ] Agent never resolves money/KYC/SLA issues themselves
- [ ] Context preserved through handoff (receiving role sees relevant info)
- [ ] Ownership transfers cleanly (not stuck in limbo)
- [ ] PII boundary respected in handoff context
- [ ] All handoffs audit-logged
