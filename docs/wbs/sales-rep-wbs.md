# WBS — Sales Rep (Developer Detail)

**Role Code:** `sales_rep`
**Phase:** MVP (core), FF (demand intel)

---

## WP1: Role Scope

### 1.1 Pipeline & LOIs Only (SAL-00) — MVP

#### Task 1.1.1: Sales Rep RBAC

**Description:** Configure sales_rep as pipeline/LOI management only — no operational platform powers.

**Subtasks:**
- Define `sales_rep` permission group: `manage_prospects`, `manage_lois`, `view_demand_intel_aggregate`, `initiate_handoffs`
- DENY: `execute_money`, `decide_disputes`, `review_kyc`, `manage_config`, `edit_reliability`, `view_consumer_pii`, `view_brand_operations`
- Scope: pre-brand pipeline only (businesses NOT yet onboarded)
- MFA required

**Acceptance Criteria:**
- [ ] Sales can manage prospects and LOIs
- [ ] Cannot access live brand operations, orders, payouts, or consumer data (403)
- [ ] Cannot create a verified brand or grant a badge
- [ ] No consumer PII access under any circumstance
- [ ] MFA enforced

---

## WP2: Pipeline Management

### 2.1 Lead/Prospect Pipeline (SAL-01) — MVP

#### Task 2.1.1: Prospect CRUD API

**Description:** Create the prospect pipeline with defined stages and duplicate detection.

**Subtasks:**
- Create `Prospect` model:
  - `business_name`, `contact_name`, `contact_email`, `contact_phone`
  - `vertical`, `area`, `notes` (TextField)
  - `stage` (prospect/contacted/loi_in_progress/loi_signed/handed_off/closed_lost)
  - `owned_by` (FK sales_rep), `created_at`, `updated_at`
- Create `POST /api/v1/sales/prospects/` — create prospect
  - Duplicate detection: flag if business_name + area matches existing prospect
- Create `GET /api/v1/sales/prospects/` — list (filterable by stage, owned_by, area)
- Create `PATCH /api/v1/sales/prospects/{id}/` — update stage/details
  - Stage transitions: only forward (prospect → contacted → ...) or to closed_lost from any stage
  - Handed-off stage: can only be set by the handoff flow (SAL-04)
- Create `PATCH /api/v1/sales/prospects/{id}/close/` — mark closed_lost with reason
- Pipeline stage NEVER grants operational access to a live brand

**Acceptance Criteria:**
- [ ] Prospects created with business details and assigned to a sales rep
- [ ] Stages enforce valid forward transitions
- [ ] Duplicate detection flags potential duplicates (doesn't block creation)
- [ ] Closed-lost requires a reason
- [ ] No pipeline stage grants access to live brand operations
- [ ] Prospects that turn out to be already-onboarded brands: flagged, not merged

---

## WP3: Letters of Intent

### 3.1 Capture LOIs (SAL-02) — MVP

#### Task 3.1.1: LOI Management API

**Description:** Create and track signed Letters of Intent with Gate 1 counting.

**Subtasks:**
- Create `LetterOfIntent` model:
  - `prospect` (FK), `status` (draft/sent/signed/expired/withdrawn)
  - `document_ref` (FileField or URL to signed document)
  - `signed_date`, `expires_at` (nullable)
  - `created_by` (FK — could be sales_rep or founder)
  - `created_at`, `updated_at`
- Create `POST /api/v1/sales/lois/` — create LOI linked to prospect
- Create `PATCH /api/v1/sales/lois/{id}/` — update status
  - "Signed" status: requires `document_ref` (cannot sign without a document)
  - "Expired"/"Withdrawn": decrements Gate 1 count
- Gate 1 counter: `GET /api/v1/sales/gate-1-progress/`
  - Returns: `{ "signed_loi_count": N, "target": 15, "progress_percent": P }`
  - Only counts status=signed LOIs
- Same LOI system used by Founder (role 38) — unified, not parallel pipelines
- LOI is COMMERCIAL INTENT only — not verification, not onboarding

**Acceptance Criteria:**
- [ ] LOI created linked to a prospect
- [ ] "Signed" requires document_ref (validation)
- [ ] Only signed LOIs count toward Gate 1 (15+ target)
- [ ] Expired/withdrawn LOIs decrement the count
- [ ] Same system used by Founder and Sales (no parallel pipeline)
- [ ] LOI ≠ verification (signing an LOI doesn't verify the brand)
- [ ] Duplicate LOIs for same prospect flagged

---

## WP4: Demand Intelligence

### 4.1 Aggregate Demand Intel (SAL-03) — FF

#### Task 4.1.1: Sales-Facing Demand Data

**Description:** Provide aggregate, anonymized demand signals for sales persuasion.

**Subtasks:**
- Create `GET /api/v1/sales/demand-intel/`
  - Params: `area`, `category`
  - Returns: `{ "signal_count": N, "trend": "growing"|"stable"|"declining", "top_categories": [...] }`
  - Data: aggregate signals by category × area (last 90 days)
  - k-anonymity: suppress cells with < 5 unique consumers
  - NO individual consumer data, NO other brand's private data
- Usage: sales rep shows prospects "N consumers in your area want X"
- Cannot export consumer lists or individual signal details

**Acceptance Criteria:**
- [ ] Returns aggregate demand by category and area
- [ ] k-anonymity suppression active (< 5 consumers → suppressed)
- [ ] No individual consumer identifiable
- [ ] No other brand's private data visible
- [ ] Cannot export consumer lists
- [ ] Useful for persuading prospects without privacy violations

---

## WP5: Handoff

### 5.1 Hand Off to Brand Success & Verification (SAL-04) — MVP

#### Task 5.1.1: Prospect Handoff API

**Description:** Transfer an interested/signed prospect to Brand Success (32) for onboarding and Verification (24) for KYC.

**Subtasks:**
- Create `POST /api/v1/sales/prospects/{id}/handoff/`
  - Body: `{ "target_roles": ["brand_success", "pa_verification"], "notes": str }`
  - Validate: prospect has a signed LOI (warn if not, allow early handoff with flag)
  - On handoff:
    - Set prospect stage = "handed_off"
    - Create handoff record: `ProspectHandoff` (prospect FK, target_role, notes, created_at)
    - Notify Brand Success agent(s) assigned to the area
    - If pa_verification included: route to KYC queue
  - Sales CANNOT onboard or verify (just hands off)
- Handoff return: `POST /api/v1/sales/prospects/{id}/return-handoff/` (by Brand Success if info missing)
  - Returns prospect to pipeline with reason; sales rep notified

**Acceptance Criteria:**
- [ ] Handoff transfers prospect context to Brand Success + Verification
- [ ] Sales cannot onboard or verify (403 on those endpoints)
- [ ] Prospect without signed LOI: warning flag but handoff allowed (early interest)
- [ ] Returned handoffs come back to the sales pipeline with a reason
- [ ] No duplicate records created on handoff
- [ ] All handoffs audit-logged

---

## WP6: Reporting

### 6.1 Pipeline Health & Gate 1 (SAL-05) — MVP

#### Task 6.1.1: Sales Reporting API

**Description:** Provide pipeline health metrics and LOI progress toward Gate 1.

**Subtasks:**
- Create `GET /api/v1/sales/reports/pipeline/`
  - Returns: prospect count by stage, aging prospects (in-stage > 14 days), conversion rates
- Create `GET /api/v1/sales/reports/gate-1/`
  - Returns: signed LOI count, target (15), percent complete, trend
- Reporting built from pipeline/LOI records + aggregate analytics only
- No consumer PII or other brand's private data in reports

**Acceptance Criteria:**
- [ ] Pipeline shows counts per stage + aging indicators
- [ ] Gate 1 progress accurate (only signed LOIs counted)
- [ ] Withdrawn/expired LOIs correctly decrement count
- [ ] Aging prospects surfaced (in a stage > 14 days)
- [ ] No consumer PII in reports
- [ ] Reports exportable (same aggregate constraints)
