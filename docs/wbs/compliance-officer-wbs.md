# WBS — Compliance Officer (Developer Detail)

**Role Code:** `compliance_officer`
**Phase:** MVP (core), FF (PCI, reporting, contact expiry), V2 (breach)

---

## WP1: Role Scope

---

### 1.1 Policy & Oversight Only (CMP-00) — MVP

#### Task 1.1.1: Compliance RBAC Configuration

**Description:** Configure compliance_officer role for policy authorship and data-request fulfilment only — no money, no disputes, no moderation, no config execution.

**Subtasks:**
- Define `compliance_officer` permission group: `author_policy`, `fulfil_data_requests`, `read_all_oversight`, `manage_retention`, `track_licensing`
- DENY: `execute_money`, `decide_disputes`, `moderate_content`, `execute_config` (toggle enforcement)
- Broad READ access for oversight — but PII minimization outside active data-subject requests
- Policy ≠ enforcement: Compliance authors, Super Admin enforces via config toggles
- MFA required

**Acceptance Criteria:**
- [ ] Compliance can author/attest policy, fulfil data requests, track licensing, manage retention
- [ ] Cannot move money, decide disputes, moderate, or toggle enforcement config (403)
- [ ] Broad read for oversight; PII minimized outside active requests
- [ ] Policy authorship distinct from enforcement execution
- [ ] MFA enforced

---

## WP2: Regulatory Licensing

---

### 2.1 SBP Payment Licensing (CMP-01) — MVP

#### Task 2.1.1: Licensing Status Tracking System

**Description:** Create a system to track the SBP payment-licensing application and its ongoing obligations.

**Subtasks:**
- Create `RegulatoryLicense` model:
  - `license_type` (sbp_payment), `status` (drafting/submitted/in_review/granted/conditions_attached)
  - `submitted_date`, `granted_date`, `conditions` (JSONField)
  - `gate_milestone` (e.g., "Gate 1: submitted")
- Create `RegulatoryObligation` model:
  - `license` (FK), `description` (TextField), `due_date`, `status` (pending/completed/overdue)
  - `completed_at`, `evidence_ref`
- Create `GET /api/v1/compliance/licensing/` — license status + obligations
- Create `PATCH /api/v1/compliance/licensing/{id}/` — update status
- Create `GET /api/v1/compliance/licensing/{id}/obligations/` — list obligations with due dates
- Alert: upcoming obligations (7 days before due) and overdue obligations surfaced in dashboard

**Acceptance Criteria:**
- [ ] License lifecycle tracked from drafting through granted
- [ ] Gate 1 milestone satisfied when status = submitted with a recorded date
- [ ] Obligations tracked with due dates; overdue surfaced
- [ ] Status changes audit-logged
- [ ] Compliance cannot execute money or change escrow config by tracking licensing

---

### 2.2 PCI SAQ-A (CMP-02) — FF

#### Task 2.2.1: Annual PCI Assessment Tracking

**Description:** Track the annual PCI SAQ-A self-assessment lifecycle.

**Subtasks:**
- Create `PCIAssessment` model:
  - `period_start`, `period_end`, `status` (in_progress/attested/overdue)
  - `attested_by` (FK), `attested_at`, `next_due_date`
  - `evidence` (M2M to uploaded files)
- Create `POST /api/v1/compliance/pci-assessments/` — create new assessment
- Create `POST /api/v1/compliance/pci-assessments/{id}/attest/` — complete + set next due
- Alert: assessment approaching due date

**Acceptance Criteria:**
- [ ] Annual cycle tracked; next-due auto-set on attestation (1 year forward)
- [ ] Attested assessments immutable (new period = new record)
- [ ] Evidence attachable
- [ ] Overdue surfaced in dashboard
- [ ] Prior-year assessments retained for inspection

---

## WP3: Data-Subject Rights

---

### 3.1 Data-Use Policy Authorship (CMP-03) — MVP

#### Task 3.1.1: Versioned Policy Management

**Description:** Create a system for authoring, versioning, and attesting the data-use policy.

**Subtasks:**
- Create `DataUsePolicy` model:
  - `version` (CharField), `content` (TextField/JSONField), `status` (draft/attested)
  - `attested_by` (FK), `attested_at`
  - `effective_from`, `superseded_by` (FK, nullable)
- Create `POST /api/v1/compliance/data-use-policy/` — new version
- Create `POST /api/v1/compliance/data-use-policy/{id}/attest/` — attest current version
- Prior versions preserved immutably (never edited in place)
- Policy content defines: what brands can/cannot see/export; buyer reputation at signal-time rule; CRM mediation rules

**Acceptance Criteria:**
- [ ] Policy versioned; prior versions immutable
- [ ] Attestation records who attested and when
- [ ] Effective-from date controls when the policy takes effect
- [ ] Policy documents: no raw PII export, buyer rep not at signal time, mediated CRM
- [ ] Authorship (Compliance) distinct from enforcement (Super Admin config)

---

### 3.2 GDPR/PDPA Fulfilment (CMP-04) — MVP

#### Task 3.2.1: Data Export Fulfilment

**Description:** Fulfil consumer data export requests producing a portable data package.

**Subtasks:**
- Create `DataSubjectRequest` model:
  - `consumer` (FK), `request_type` (export/erasure), `status` (received/processing/completed/blocked)
  - `received_at`, `completed_at`, `blocking_reason` (nullable)
  - `fulfilled_by` (FK compliance officer)
- On export request (routed from consumer self-service or support):
  - Compile: profile, signals, orders, disputes, reviews, payment metadata
  - Format as JSON (portable, machine-readable)
  - Upload to secure storage with signed URL
  - Mark status=completed; notify consumer
- NEVER include: other users' PII, raw card numbers, internal fraud case data

**Acceptance Criteria:**
- [ ] Export contains all consumer's personal data categories
- [ ] Portable format (JSON)
- [ ] No other user's PII included
- [ ] Completed within regulatory timeframe (30 days GDPR)
- [ ] Delivery via secure signed URL
- [ ] Fulfilment logged in audit (without storing erased PII values)

---

#### Task 3.2.2: Data Erasure Fulfilment

**Description:** Execute consumer data erasure (soft-delete + PII erasure) while retaining de-identified financial records.

**Subtasks:**
- On erasure request:
  - Check blockers: open orders, open disputes → if found, status=blocked with reason
  - When clear: execute erasure cascade:
    - Soft-delete: consumer account, signals, non-financial records
    - PII erasure: null/hash name, email, phone, address fields
    - Financial retention: order amounts, escrow ledger entries retained with consumer FK nullified (de-identified)
    - Signal purge: remove from brand dashboards in real-time
    - Vector purge: remove from RAG recommendation index (WP6 of RAG pipeline)
    - Token revocation: invalidate all JWT tokens
  - Mark status=completed; notify consumer
- NEVER delete: audit log entries (they are de-identified, not erased)
- Log completion in audit (what was erased, NOT the erased values)

**Acceptance Criteria:**
- [ ] Open orders/disputes block erasure (with clear reason)
- [ ] PII fields erased/hashed on completion
- [ ] Financial records retained in de-identified form
- [ ] Signals purged from brand dashboards in real-time
- [ ] RAG vectors removed within 24h
- [ ] JWT tokens revoked immediately
- [ ] Audit log entries NOT deleted (immutable)
- [ ] Re-signup creates fresh account (no history recovery)

---

## WP4: Audit-Log Retention

---

### 4.1 5-Year Retention (CMP-05) — MVP

#### Task 4.1.1: Retention Policy Enforcement

**Description:** Ensure audit log entries are retained for minimum 5 years with tamper-evidence.

**Subtasks:**
- Configure audit log storage with 5-year retention policy:
  - DB: `AuditLog` table with no DELETE permission for any role
  - Backup: daily snapshots to cold storage (GCS Coldline) with 5-year lifecycle
- Tamper-evidence: sequential IDs + hash chain (each entry includes hash of previous entry)
  - Gaps or reordering are detectable by verifying the chain
- Legal hold support: retention can be extended beyond 5 years (never shortened below)
- Compliance can configure retention (e.g., extend for legal hold) but CANNOT delete entries
- Periodic integrity check (Celery weekly): verify hash chain continuity

**Acceptance Criteria:**
- [ ] No audit entry deleted before 5-year retention expires
- [ ] Hash chain makes tampering/gaps detectable
- [ ] Weekly integrity check runs and alerts on inconsistency
- [ ] Legal hold can extend retention (never shorten below 5 years)
- [ ] No role (including Compliance and Super Admin) can edit/delete entries
- [ ] Cold storage backup survives primary DB loss

---

## WP5: Contact-Data Expiry (CMP-08) — FF

---

#### Task 5.1.1: Subscribe/Unsubscribe Consent State

**Description:** Implement subscribe consent state (distinct from Favorite) and contact-data expiry after unsubscribe.

**Subtasks:**
- Create `ConsumerBrandSubscription` model:
  - `consumer` (FK), `brand` (FK), `status` (subscribed/unsubscribed)
  - `subscribed_at`, `unsubscribed_at`
  - Distinct from `ConsumerFavorite` (separate model, separate semantics)
- On unsubscribe:
  - Schedule contact-data expiry: X days after last fulfilled order with this brand
  - Create Celery delayed task to remove mediated contact linkage at expiry
- On re-subscribe within expiry window: cancel the expiry
- Favorite ≠ subscribe: unsubscribing doesn't remove favorite, favoriting doesn't auto-subscribe
- Contact data is MEDIATED-ONLY: brands NEVER receive raw consumer contact for direct outreach

**Acceptance Criteria:**
- [ ] Subscribe and Favorite are independent relationships
- [ ] Unsubscribe triggers contact-data expiry after configured days
- [ ] Re-subscribe cancels pending expiry
- [ ] Brands never receive raw contact data (mediated CRM only)
- [ ] Subscribe/unsubscribe events audit-logged
- [ ] Open orders maintain mediated contact until order completes + expiry window
