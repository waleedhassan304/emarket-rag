# WBS — Verification / KYC Reviewer (Developer Detail)

**Role Code:** `pa_verification`
**Phase:** MVP (core), FF (re-checks/appeals)

---

## WP1: Role Scope

---

### 1.1 PII-for-Verification-Only Scope (VKR-00) — MVP

#### Task 1.1.1: KYC Reviewer RBAC Configuration

**Description:** Define pa_verification role with PII access scoped to verification cases only.

**Subtasks:**
- Define `pa_verification` permission group: `review_verification`, `approve_verification`, `reject_verification`, `manage_claims`, `issue_badge`, `revoke_badge`
- DENY: `moderate_content`, `execute_money`, `decide_disputes`, `manage_config`
- PII access: only through a verification case (not bulk consumer/brand PII access)
- MFA required; step-up for approve/reject decisions

**Acceptance Criteria:**
- [ ] Reviewer can access KYC documents only within an assigned verification case
- [ ] Cannot browse consumer PII, dispute data, or money surfaces
- [ ] Cannot moderate content or change platform config
- [ ] MFA enforced; decisions require step-up auth
- [ ] Every PII access logged with case reference

---

## WP2: Verification Review

---

### 2.1 Review Submissions (VKR-01) — MVP

#### Task 2.1.1: Verification Case Management API

**Description:** Create the verification case lifecycle with document review and decision recording.

**Subtasks:**
- Create `VerificationCase` model:
  - `brand` (FK), `status` (pending/approved/rejected/resubmission_requested)
  - `documents` (M2M to uploaded files), `identity_data` (JSONField, encrypted at rest)
  - `assigned_reviewer` (FK, nullable), `decision_reason` (TextField)
  - `created_at`, `decided_at`, `decided_by` (FK)
- Create `GET /api/v1/verification/cases/` — queue of pending cases
  - Default sort: launch-vertical first (food/retail), then by submitted_at
- Create `GET /api/v1/verification/cases/{case_id}/` — case detail with documents
  - Present: business registration docs, identity photos, submitted data
  - Encrypted PII decrypted only in the reviewer's session (never in API response cache)
- Create `POST /api/v1/verification/cases/{case_id}/request-resubmission/`
  - Body: `{ "missing_items": [...], "notes": str }`
  - Status → resubmission_requested; brand notified

**Acceptance Criteria:**
- [ ] Cases queued with launch-vertical priority
- [ ] Documents accessible only within the case context
- [ ] PII encrypted at rest; decrypted only during active review session
- [ ] Resubmission requests notify the brand with specific missing items
- [ ] Reviewer assigned to a case (prevents others from accessing same case's PII)
- [ ] All access logged per case

---

### 2.2 Approve/Reject with Reasons (VKR-02) — MVP

#### Task 2.2.1: Verification Decision API

**Description:** Record the reviewer's approve or reject decision with consequences.

**Subtasks:**
- Create `POST /api/v1/verification/cases/{case_id}/decide/`
  - Body: `{ "decision": "approve"|"reject", "reason": str }`
  - Requires step-up MFA
  - On **approve**:
    - Set brand `verified=true`
    - Trigger badge issuance (VKR-04)
    - Unlock payout eligibility (brand can now set up payout account)
    - Update onboarding checklist
    - Notify brand
  - On **reject**:
    - Set case status=rejected with reason
    - Allow resubmission
    - Brand retains profile but NO badge, NO payouts
    - Notify brand with actionable reason
- Decision is FINAL for this submission (brand resubmits → new case)

**Acceptance Criteria:**
- [ ] Approve: brand verified, badge issued, payouts unlocked
- [ ] Reject: reason recorded, resubmission allowed, no badge/payouts
- [ ] Step-up MFA required for decision
- [ ] Decision cannot be silently changed (new case for resubmission)
- [ ] Reviewer identity recorded on decision
- [ ] Reviewer cannot execute money (even after approving verification)

---

## WP3: Verified Badge

---

### 3.1 Issue/Revoke Badge (VKR-04) — MVP

#### Task 3.1.1: Badge Lifecycle Management

**Description:** Manage the verified badge lifecycle — issue on approval, revoke on status change.

**Subtasks:**
- Create `VerifiedBadge` model:
  - `brand` (OneToOne), `issued_at`, `issued_by` (FK reviewer)
  - `revoked_at` (nullable), `revoked_by` (nullable), `revoke_reason`
  - `status` (active/suspended/revoked)
- On verification approval: create badge with status=active
- On suspension/revocation:
  - Set status accordingly
  - Immediately remove badge from all public surfaces
  - Block payout eligibility
- Brand CANNOT self-assert a badge (no API/UI for it)
- Badge visible on: brand profile, offers, comparison views

**Acceptance Criteria:**
- [ ] Badge issued automatically on verification approval
- [ ] Badge removed immediately on revocation (within 1 second on public surfaces)
- [ ] Brand cannot create/modify their own badge
- [ ] Revocation blocks payouts
- [ ] Badge issuance/revocation fully audit-logged

---

## WP4: Claim-and-Verify

---

### 4.1 Manage Stub Claims (VKR-03) — MVP

#### Task 4.1.1: Stub Claim Process

**Description:** Manage the claim flow where a prospective owner claims a platform-seeded stub profile.

**Subtasks:**
- Create `StubClaim` model:
  - `stub_brand` (FK), `claimant_user` (FK), `verification_case` (FK)
  - `status` (pending/approved/rejected/blocked)
  - `created_at`, `decided_at`
- Flow:
  1. Claimant initiates claim → `POST /api/v1/verification/claims/`
  2. System creates a verification case for the claimant
  3. Reviewer reviews verification (VKR-01/02)
  4. On approve: bind stub to claimant, block further claims, preserve platform-computed data
  5. On reject: claim rejected; stub remains claimable by others
- One-owner enforcement: if a stub already has an approved claim, reject new claims immediately
- Platform-computed data (demand signals, canonical-product reviews) preserved through claim

**Acceptance Criteria:**
- [ ] Only one claim can succeed per stub (one owner per brand)
- [ ] Claim requires passing verification
- [ ] Platform-computed data survives the claim intact
- [ ] Competing claims: first to verify wins; others rejected
- [ ] Fraudulent claims: can be rejected without granting access
- [ ] All claims and decisions audit-logged

---

## WP5: Re-checks & Appeals

---

### 5.1 Re-checks & Suspensions (VKR-06) — FF

#### Task 5.1.1: Re-Verification System

**Description:** Implement periodic or risk-driven re-checks and the suspension/appeal lifecycle.

**Subtasks:**
- Create `ReverificationRequest` model:
  - `brand` (FK), `trigger_reason` (periodic/risk_driven/fraud_flag)
  - `status` (requested/submitted/passed/failed), `deadline`
- Trigger re-check:
  - Periodic: configurable interval (e.g., annually)
  - Risk-driven: on fraud flag from Fraud/T&S Analyst (27)
- On failure:
  - Suspend brand: remove badge, block payouts, protect in-flight buyers (hold escrow)
  - Notify brand with appeal instructions
- Appeal: `POST /api/v1/verification/appeals/`
  - Creates appeal case → reviewer decides
  - On success: restore badge + payouts
  - On failure: suspension remains

**Acceptance Criteria:**
- [ ] Re-checks triggerable periodically or by fraud flags
- [ ] Failed re-check suspends brand (badge + payouts removed)
- [ ] In-flight orders protected (escrow held, buyers not harmed)
- [ ] Appeal process available with clear decision lifecycle
- [ ] Successful appeal restores status
- [ ] Verification status changes never trigger money movement (Finance does that)

---

## WP6: Queue Prioritization

---

### 6.1 Launch-Vertical First (VKR-05) — MVP

#### Task 6.1.1: Priority Queue Ordering

**Description:** Sort the verification queue so launch-vertical brands (food/retail) are reviewed first.

**Subtasks:**
- Add `priority_score` computed field to verification cases:
  - Launch vertical (food_beverage/retail): +100
  - Age of submission: +1 per hour waiting
  - Re-check (risk_driven): +50
- Queue API (`GET /api/v1/verification/cases/`) orders by priority_score DESC
- Same criteria applied regardless of priority (no lowered bar for high-priority)

**Acceptance Criteria:**
- [ ] Food/retail brands appear before other verticals in the queue
- [ ] Within same vertical: oldest submissions first
- [ ] Priority affects ordering ONLY — never the decision criteria
- [ ] Non-launch verticals are not starved indefinitely (age factor helps)
