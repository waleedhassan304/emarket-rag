# WBS — Founder (Developer Detail)

**Role Code:** `founder`
**Phase:** MVP (core), FF (carrier negotiations)

---

## WP1: Role Scope

### 1.1 Off-Platform Commercial + Oversight Only (FND-00) — MVP

#### Task 1.1.1: Founder RBAC — No Hidden Super-User

**Description:** Configure the founder role as off-platform commercial ownership + read-only oversight, with NO hidden god-mode powers.

**Subtasks:**
- Define `founder` permission group: `track_commercial_agreements`, `capture_lois`, `access_staging_demos`, `view_aggregate_dashboards`, `view_gate_progress`
- DENY: `execute_money`, `decide_disputes`, `moderate_content`, `review_kyc`, `configure_platform`, `edit_reliability`, `suspend_brands`
- On-platform actions route through owning roles:
  - Brand onboarding → Brand Success (32) flow
  - LOI capture → Sales LOI system (same as role 33)
  - Data viewing → aggregate read roles
- No separation-of-duties bypass; same audit requirements as any other role
- MFA required

**Acceptance Criteria:**
- [ ] Founder has commercial tracking + read-only oversight
- [ ] Cannot bypass any separation-of-duties rule (403 on all restricted actions)
- [ ] On-platform actions use the same role-gated surfaces as everyone else
- [ ] No "just this once" god-mode path exists (use break-glass via Eng On-Call if needed)
- [ ] MFA enforced; every action audit-logged

---

## WP2: Courier & Carrier Agreements

### 2.1 Rider/Bykea Agreement (FND-01) — MVP

#### Task 2.1.1: Commercial Agreement Tracking

**Description:** Track the Rider/Bykea logistics commercial agreement status without granting any escrow-release authority.

**Subtasks:**
- Create `CommercialAgreement` model:
  - `partner_name` (str), `agreement_type` (courier/carrier/logistics)
  - `status` (negotiating/signed/active/suspended/terminated)
  - `signed_date`, `effective_from`, `terms_summary` (TextField)
  - `markets` (ArrayField: PKR/GBP/USD/AED regions covered)
  - `owned_by` (FK founder), `created_at`, `updated_at`
- Create `GET /api/v1/founder/agreements/` — list all agreements
- Create `PATCH /api/v1/founder/agreements/{id}/` — update status
- NEVER grants: escrow release authority, courier credentials, delivery code access
- Agreement active ≠ runtime availability (technical integration is separate)

**Acceptance Criteria:**
- [ ] Agreement tracked with full lifecycle (negotiating → active)
- [ ] Status changes audit-logged with founder identity
- [ ] Founder cannot release escrow or issue courier credentials
- [ ] Active agreement status does NOT mean the integration is live (separate concern)
- [ ] No Pulse credential issued to third-party couriers as a consequence of this agreement
- [ ] The courier remains an integration, never a Pulse actor

---

### 2.2 Carrier Negotiations (FND-02) — FF

#### Task 2.2.1: Delivery Partner Records

**Description:** Track additional carrier/logistics partners beyond Rider/Bykea.

**Subtasks:**
- Same `CommercialAgreement` model (FND-01) with different partner entries
- Per-partner: market scope (which regions/currencies covered)
- Commercial "active" != runtime availability (explicit separation)
- Cannot alter live order routing by changing commercial status

**Acceptance Criteria:**
- [ ] Multiple partners trackable independently
- [ ] Market scope recorded per partner
- [ ] Changing commercial status never affects live orders
- [ ] Offboarding a partner doesn't break in-flight orders (escrow mechanics protect)

---

## WP3: Early Sales & LOIs

### 3.1 Capture Early LOIs (FND-03) — MVP

#### Task 3.1.1: Founder LOI Capture

**Description:** Capture brand LOIs using the same system Sales Rep (33) uses — unified pipeline, no parallel.

**Subtasks:**
- Founder uses SAME LOI endpoints as Sales Rep: `POST /api/v1/sales/lois/`
  - `created_by` tracks whether it was founder or sales rep
  - Gate 1 count includes both sources
- Prospect management: founder can create prospects same as sales
- Handoff to sales: when a Sales Rep is staffed, founder-originated LOIs can be transferred
  - `PATCH /api/v1/sales/lois/{id}/transfer/` (change ownership to sales rep)
  - No duplicate creation on transfer
- Same audit trail for both founder and sales-originated LOIs

**Acceptance Criteria:**
- [ ] Same LOI system used by both founder and sales (unified)
- [ ] Gate 1 counts LOIs from both sources equally
- [ ] Founder can transfer LOI ownership to sales (clean handoff)
- [ ] No parallel pipeline (auditors see one unified system)
- [ ] LOI signing does NOT verify the brand (verification is separate)

---

## WP4: Staging Demos

### 4.1 Demo Environments (FND-04) — MVP

#### Task 4.1.1: Demo/Staging Environment Access

**Description:** Provide demo environments with seeded data for founder to demo to prospects/investors.

**Subtasks:**
- Create demo/staging environment (Docker Compose or k8s namespace):
  - Seeded with realistic but fake data (no production PII)
  - Brands: 10+ fake brands with catalogs, offers, orders, reviews
  - Consumers: 50+ fake consumers with signal histories
  - Data refreshable via `make seed-demo-data` command
- Founder access: `GET /api/v1/demo/access/` — returns staging environment URL + temporary credentials
- Isolation: staging writes NEVER reach production; staging reads NEVER query production PII
- Activity logged in staging audit trail (separate from production audit)

**Acceptance Criteria:**
- [ ] Demo environment uses seeded fake data (no real PII)
- [ ] Completely isolated from production (no data leakage in either direction)
- [ ] Seeded data is realistic and current (refreshable)
- [ ] Founder can demo all flows without touching real users
- [ ] Investor DD requests for live data: routed to governed access (Read-Only Auditor), NOT production demos
- [ ] Demo sessions logged in staging audit

---

## WP5: Executive Oversight

### 5.1 Aggregate Dashboards (FND-05) — MVP

#### Task 5.1.1: Executive Dashboard API

**Description:** Provide aggregate, read-only dashboards showing supply/demand health and gate progress.

**Subtasks:**
- Create `GET /api/v1/founder/dashboard/`
  - Returns:
    - Supply: active brands count, brands by vertical, coverage map
    - Demand: signal count (30-day), growth trend, top categories
    - Gate 1 progress: signed LOI count vs 15 target
    - Gate 4 progress: activated brands count vs 20 target
    - Platform health: aggregate order volume, dispute rate, reliability distribution
  - All data aggregate (no individual consumer or brand private data)
  - k-anonymity: suppress any segment with < 5 entities
- Read-only: no action buttons, no config modification, no money execution
- Same governed analytics layer as Data Analyst (35)

**Acceptance Criteria:**
- [ ] Dashboard shows aggregate supply/demand + gate progress
- [ ] No row-level PII visible
- [ ] Cannot take any action from the dashboard (read-only)
- [ ] k-anonymity suppression active on narrow segments
- [ ] Metrics consistent with owning roles' systems (LOI count matches sales system)
- [ ] Drill-down to individuals blocked (governed analytics layer)
