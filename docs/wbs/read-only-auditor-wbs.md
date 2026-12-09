# WBS — Read-Only Auditor (Developer Detail)

**Role Code:** `readonly_auditor`
**Phase:** MVP (core), FF (evidence packs)

---

## WP1: Role Scope

### 1.1 Observe Everything, Act on Nothing (AUD-00) — MVP

#### Task 1.1.1: Auditor RBAC — Universal Read, Zero Write

**Description:** Configure readonly_auditor with read access across all surfaces but every write path denied at the permission layer.

**Subtasks:**
- Define `readonly_auditor` permission group: grant READ on every model/surface; DENY all mutations
- Every mutating endpoint: check permission; if readonly_auditor → 403 + audit the denied attempt
- No action affordances in any view (approve/reject/execute buttons absent)
- Even "safe" GETs that trigger side effects (logging viewed, marking read): treated as writes and denied
- Time-boxed engagement model: access bound to a `AuditorEngagement` record with start/end
- MFA required; access auto-expires at engagement end

**Acceptance Criteria:**
- [ ] Auditor can read every surface: signals, offers, orders, disputes, verification, moderation, finance, config, audit log
- [ ] Auditor cannot perform any mutating action (403 on every write path)
- [ ] Direct API mutation attempts logged in audit
- [ ] No standing access — requires active engagement
- [ ] Access auto-expires at engagement end
- [ ] De-identified by default (PII only on legal basis)

---

## WP2: Audit Log

### 2.1 Read Full Immutable Log (AUD-01) — MVP

#### Task 2.1.1: Full Audit Log Read API

**Description:** Provide unrestricted read access to the immutable audit log with filtering.

**Subtasks:**
- Create `GET /api/v1/auditor/audit-log/`
  - Requires: active engagement + readonly_auditor role
  - Filterable by: actor, action_type, target_entity, date_range
  - Paginated: cursor-based (append-only log, cursor = sequence ID)
  - Returns: all fields per entry (actor, action, target, timestamp, outcome, before/after for config)
  - PII within entries: governed by engagement legal basis (de-identified by default, unmask on basis)
- Cannot edit/delete any entry (no mutation endpoints on audit log)
- Auditor's own reads: themselves written as audit entries (recursive — self-referential)
- Tamper-evidence: sequential IDs + hash chain visible to auditor for gap detection

**Acceptance Criteria:**
- [ ] All audit entries readable (no domain redacted from the log)
- [ ] Cannot edit, delete, or append entries
- [ ] Filterable by all standard dimensions
- [ ] PII within entries governed by engagement legal basis
- [ ] Auditor's reads are themselves logged
- [ ] Hash chain visible for tamper detection
- [ ] Large ranges paginated without silent truncation

---

## WP3: Operational Surfaces

### 3.1 Observe All Surfaces (AUD-02) — MVP

#### Task 3.1.1: Read-Only Surface Views

**Description:** Grant observation access to every operational surface without action affordances.

**Subtasks:**
- Create read-only API endpoints (or reuse existing GETs with auditor role check):
  - `/api/v1/auditor/signals/` — all signals (no signal creation)
  - `/api/v1/auditor/offers/` — all offers (no offer send)
  - `/api/v1/auditor/orders/` — all orders (no status advancement)
  - `/api/v1/auditor/disputes/` — all disputes (no decision)
  - `/api/v1/auditor/verification/` — all cases (no approve/reject)
  - `/api/v1/auditor/moderation/` — all moderation items (no action)
  - `/api/v1/auditor/finance/` — payout/reconciliation records (no execution)
  - `/api/v1/auditor/config/` — current platform config (no edit)
- Every value labelled with provenance: `{ "source": "platform_computed" | "brand_supplied" }`
- PII de-identified by default across all surfaces
- Live updates: auditor can observe state changes as they happen (WebSocket read-only)

**Acceptance Criteria:**
- [ ] Every surface observable without mutation
- [ ] Provenance label per field (platform-computed vs brand-supplied)
- [ ] PII de-identified by default; legal basis unmask available (AUD-04)
- [ ] No action affordance rendered or available
- [ ] Opening a surface creates NO state (no "viewed" markers, no locks)
- [ ] New surfaces default to DENY until explicitly wired for auditor read

---

## WP4: PII Governance

### 4.1 De-Identified by Default (AUD-04) — MVP

#### Task 4.1.1: Engagement-Scoped PII Governance

**Description:** Default all auditor views to de-identified; expose row-level PII only under documented legal basis.

**Subtasks:**
- Create `AuditorEngagement` model:
  - `auditor` (FK), `engagement_name` (str: "Q1 Regulatory Review"), `purpose` (pen_test/regulatory/investor_dd)
  - `legal_basis` (TextField: documenting why PII access is permitted, nullable)
  - `pii_fields_permitted` (ArrayField: which fields the basis covers, e.g., ["consumer_email", "brand_owner_name"])
  - `start_date`, `end_date`, `status` (active/expired/revoked)
- Default view: all consumer/brand PII fields show pseudonymized values
  - Consistent pseudonymization within engagement (same entity → same pseudonym)
  - Isolated across engagements (re-engagement gets new pseudonyms)
- If engagement has legal basis:
  - `GET /api/v1/auditor/{surface}/?unmask=true` returns real values for permitted fields only
  - Every unmask logged: field, entity, engagement, timestamp
- On engagement end: all unmask capability revoked; views revert to de-identified

**Acceptance Criteria:**
- [ ] Default view: all PII pseudonymized
- [ ] Pseudonyms consistent within engagement (linkage preserved for analysis)
- [ ] Pseudonyms isolated across engagements (no cross-engagement tracking)
- [ ] PII unmask only with documented legal basis + only permitted fields
- [ ] Every unmask logged in audit
- [ ] Engagement end reverts all views to de-identified
- [ ] Free-text fields (notes, messages) also de-identified (not just structured PII)

---

## WP5: Evidence Packs

### 5.1 Generate Evidence Packs (AUD-05) — FF

#### Task 5.1.1: Evidence Pack Export

**Description:** Allow auditor to assemble observed entries into a read-only evidence pack for regulators/investors.

**Subtasks:**
- Create `POST /api/v1/auditor/evidence-packs/`
  - Body: `{ "entries": [audit_entry_ids], "surfaces": [surface_snapshots], "notes": str }`
  - Generates a self-describing document: engagement name, generation timestamp, applied PII governance, contents
  - Same PII governance as on-screen (de-identified unless legal basis permits)
  - Same provenance labels in the pack
- Create `GET /api/v1/auditor/evidence-packs/{id}/download/` — signed URL, 7-day expiry
- Cannot generate packs after engagement ends (403)
- Pack generation logged in audit

**Acceptance Criteria:**
- [ ] Evidence pack is a read-only export (no state change)
- [ ] PII governance matches on-screen rules
- [ ] Provenance labels preserved in pack
- [ ] Self-describing (engagement, timestamp, governance applied)
- [ ] Cannot generate after engagement ends
- [ ] Download via signed URL with expiry
- [ ] Pack generation audit-logged with full scope

---

## WP6: Engagement Lifecycle

### 6.1 Time-Boxed Engagement (AUD-06) — MVP

#### Task 6.1.1: Engagement Provisioning & Expiry

**Description:** Bind auditor access to a named engagement with automatic expiry.

**Subtasks:**
- Create `AuditorEngagement` provisioning (by Super Admin):
  - `POST /api/v1/admin/auditor-engagements/`
  - Body: `{ "auditor_id": str, "name": str, "purpose": str, "start_date": date, "end_date": date, "legal_basis": str|null, "pii_fields_permitted": [...]|null }`
- Auto-expire: Celery delayed task at `end_date` → set status=expired, revoke all access
- Extension: `PATCH /api/v1/admin/auditor-engagements/{id}/` — extend end_date (audited)
- Early revocation: `POST /api/v1/admin/auditor-engagements/{id}/revoke/` — immediate
- After expiry: any auditor read attempt → 403 "Engagement expired"
- Re-engagement: new engagement required (fresh pseudonyms, fresh grants)

**Acceptance Criteria:**
- [ ] No standing auditor access (always engagement-bound)
- [ ] Auto-expires at end_date
- [ ] Extension and early revocation supported and audited
- [ ] Expired auditor gets 403 on all reads
- [ ] Re-engagement creates new pseudonym set (no carryover)
- [ ] Provisioning and expiry events audit-logged
