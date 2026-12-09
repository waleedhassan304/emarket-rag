# WBS — Content Moderator (Developer Detail)

**Role Code:** `pa_moderation`
**Phase:** MVP (core), FF (ghost listings)

---

## WP1: Role Scope

---

### 1.1 Content-Only Scope (MOD-00) — MVP

#### Task 1.1.1: Moderator RBAC Configuration

**Description:** Define the pa_moderation role as content-only: deny PII, money, disputes, verification, and config.

**Subtasks:**
- Define `pa_moderation` permission group: `review_content`, `approve_content`, `reject_content`, `warn_brand`, `escalate_suspension`, `flag_pii_content`
- DENY: `view_consumer_pii`, `view_verification_docs`, `execute_money`, `decide_disputes`, `manage_config`, `suspend_brand`
- Note: moderator can ESCALATE toward suspension but cannot EXECUTE it
- MFA required for sign-in

**Acceptance Criteria:**
- [ ] Moderator can: review, approve, reject, warn, escalate, flag PII-content
- [ ] Moderator cannot: view PII, execute money, decide disputes, change config, directly suspend
- [ ] API rejects all non-content actions with 403
- [ ] Suspension requires escalation to authorized role (Super Admin)
- [ ] MFA enforced on login

---

## WP2: Content Moderation

---

### 2.1 Moderate Brand Photos & Content (MOD-01) — MVP

#### Task 2.1.1: Content Review Queue API

**Description:** Create the API for moderators to review brand-submitted content (photos, gallery, descriptions).

**Subtasks:**
- Create `ContentReviewItem` model:
  - `brand` (FK), `content_type` (cover/logo/gallery/description)
  - `content_url` or `content_text`, `submitted_at`
  - `status` (pending/approved/rejected/flagged)
  - `reviewed_by` (FK, nullable), `reviewed_at`, `rejection_reason`
- Create `GET /api/v1/moderation/content-queue/` — paginated queue
  - Default sort: launch-vertical brands first, then by submitted_at (oldest first)
  - Filterable by: content_type, brand_vertical, status
- Create `GET /api/v1/moderation/content-queue/{item_id}/` — item detail with the content
  - Show: the image/text content, brand display name (non-PII metadata), content type
  - Do NOT show: brand owner identity, contact details, verification docs

**Acceptance Criteria:**
- [ ] Queue shows pending content items ordered by priority
- [ ] Launch-vertical content (food/retail) surfaces first
- [ ] Content detail shows the media/text without exposing brand PII
- [ ] Moderator cannot see verification docs or consumer data
- [ ] Queue updates in real-time when new content is submitted

---

### 2.2 Handle PII-in-Content (MOD-02) — MVP

#### Task 2.2.1: PII-Bearing Content Detection & Blocking

**Description:** When content contains incidental PII (faces, receipts, phone numbers in images), allow moderator to block it without accessing the underlying identity data.

**Subtasks:**
- Add `rejection_reason` choice: `contains_pii`
- When moderator rejects for PII:
  - Content removed from public profile
  - Brand notified: "Content rejected: contains personal information. Please re-upload without PII."
  - Audit log records the rejection (references the content item, NOT the PII itself)
- If the PII case requires identity-level handling (e.g., a leaked ID document):
  - Create `POST /api/v1/moderation/content-queue/{item_id}/escalate-compliance/`
  - Routes to Compliance Officer (29) for identity-data handling
  - Moderator never sees or handles the personal data beyond the content surface

**Acceptance Criteria:**
- [ ] Moderator can reject content for PII reason
- [ ] Rejection reason stored; PII itself NOT stored in moderation records
- [ ] Identity-level cases escalated to Compliance (moderator never handles identity data)
- [ ] Brand receives a clear reason for rejection
- [ ] Audit entry references content item, not personal data content

---

## WP3: Policy Enforcement

---

### 3.1 Prohibited Items & Age Gating (MOD-03) — MVP

#### Task 3.1.1: Policy Rules Engine

**Description:** Implement the content policy enforcement including item-level age/eligibility gating.

**Subtasks:**
- Create `ContentPolicy` model:
  - `rule_type` (prohibited_item/age_restricted/content_violation)
  - `rule_definition` (JSONField: keywords, categories, image classifiers)
  - `consequence` (remove/warn/escalate)
  - `age_restriction` (nullable IntegerField: minimum age for purchase)
- Create `PolicyViolation` model:
  - `content_item` (FK), `policy_rule` (FK), `confirmed_by` (FK moderator)
  - `action_taken` (removed/warned/escalated), `created_at`
- Item-level age gating [D23]:
  - A café (brand) is permitted; specific items (alcohol/nicotine) are age-restricted
  - Flag at item level, not brand level
  - Age-restricted items: blocked from purchase without age verification, NOT blocked from display
- Repeat violations:
  - Track warning count per brand per rule_type
  - Threshold crossed → auto-flag for escalation (not auto-suspend)

**Acceptance Criteria:**
- [ ] Prohibited items detected and removed; brand warned
- [ ] Age-restricted items flagged at the ITEM level (brand stays active)
- [ ] "Permitted brand with banned items" model works (café with alcohol)
- [ ] Repeat violations tracked; threshold triggers escalation flag
- [ ] Moderator does not auto-suspend (escalation to Super Admin required)
- [ ] Policy applied consistently across launch verticals first

---

## WP4: Moderation Queue

---

### 4.1 Consumer-Report Queue (MOD-04) — MVP

#### Task 4.1.1: Report Ingestion & Queue Management

**Description:** Build the queue fed by consumer reports with deduplication, prioritization, and clustering.

**Subtasks:**
- Create `ConsumerReport` model:
  - `reporter` (FK consumer), `target_brand` (FK), `target_content` (FK nullable)
  - `reason` (CharField: misleading/inappropriate/prohibited/privacy/other)
  - `description` (TextField), `created_at`
  - `queue_item` (FK to ContentReviewItem — deduplicated)
- On new report:
  - Check if a queue item already exists for this content → link report to existing item (dedupe)
  - If new: create queue item with priority based on report severity + brand vertical
  - If multiple reports cluster on same brand: surface clustering pattern to moderator
- Create `GET /api/v1/moderation/reports/` — list reports (for context on a queue item)
- Anti-spam: rate-limit reports per consumer (max 10/day); flag retaliatory patterns

**Acceptance Criteria:**
- [ ] Duplicate reports on same content deduplicated into one queue item
- [ ] Queue prioritized by severity + launch-vertical
- [ ] Report clustering surfaced (multiple reports on same brand = pattern indicator)
- [ ] Anti-spam: per-consumer rate limiting on reports
- [ ] Reports that are really disputes/fraud routed to correct role (not stuck in moderation)
- [ ] No auto-penalty from report volume alone

---

## WP5: Actions & Escalation

---

### 5.1 Moderation Actions (MOD-05) — MVP

#### Task 5.1.1: Action Execution API

**Description:** Allow moderator to apply actions on queue items: approve, reject, warn.

**Subtasks:**
- Create `POST /api/v1/moderation/content-queue/{item_id}/action/`
  - Body: `{ "action": "approve"|"reject"|"warn", "reason": str (required for reject/warn) }`
  - **Approve**: content goes live; queue item closed
  - **Reject**: content removed from public profile; brand notified with reason
  - **Warn**: content may stay or be removed; warning recorded against brand
- Warning tracking: `BrandWarning` model with `brand`, `warning_type`, `content_ref`, `issued_by`, `created_at`
- When warning count >= threshold → queue item auto-flagged for escalation
- Reversal: `POST /api/v1/moderation/content-queue/{item_id}/reverse/`
  - Restores content; records reversal in audit log
  - Only possible within 72h of original action

**Acceptance Criteria:**
- [ ] Approve publishes content; reject removes it
- [ ] Reject/warn require a reason
- [ ] Warnings tracked per brand; threshold triggers escalation flag
- [ ] Reversal possible within 72h (for erroneous rejections)
- [ ] All actions (including reversals) written to immutable audit log
- [ ] No "suspend" action available to moderator (only escalation)

---

### 5.2 Escalate to Suspension (MOD-06) — MVP

#### Task 5.2.1: Suspension Escalation API

**Description:** Allow moderator to escalate severe/repeat violations for brand suspension — without executing the suspension.

**Subtasks:**
- Create `SuspensionEscalation` model:
  - `brand` (FK), `escalating_moderator` (FK), `evidence_items` (M2M to ContentReviewItem)
  - `recommendation` (TextField: what outcome the moderator recommends)
  - `severity` (CharField: high/critical)
  - `status` (pending/accepted/declined), `decided_by` (FK Super Admin, nullable)
  - `created_at`, `decided_at`
- Create `POST /api/v1/moderation/escalate-suspension/`
  - Body: `{ "brand_id": str, "evidence_item_ids": [...], "recommendation": str, "severity": str }`
  - Routes to Super Admin queue for decision
  - Does NOT remove badge or payouts (that's the downstream decision)
- When Super Admin accepts: suspension is applied (badge removed, payouts blocked)
- When declined: escalation closed with rationale; content actions from MOD-05 still stand

**Acceptance Criteria:**
- [ ] Moderator can create escalation with evidence and recommendation
- [ ] Moderator CANNOT execute suspension directly (no badge removal, no payout block)
- [ ] Escalation routes to Super Admin for decision
- [ ] Declined escalation: content moderation actions still valid
- [ ] Repeat escalations on same brand aggregated for the decision-maker
- [ ] All escalations audit-logged with full evidence chain

---

## WP6: Ghost Listings

---

### 6.1 Ghost-Listing Invite (MOD-07) — FF

#### Task 6.1.1: Ghost Listing Moderation

**Description:** Moderate ghost listings (view-only, public-source brand entries) and ensure anonymised invites never reveal consumers.

**Subtasks:**
- Create `GhostListing` model:
  - `brand_name` (from public source), `category`, `area`
  - `source` (CharField: public_directory/manual_entry)
  - `status` (active/moderated/claimed)
  - `invite_count` (IntegerField — how many "notify them" triggers)
- Ghost listing content moderation: same policy rules as regular content (MOD-03)
- "Notify them" anonymised invite:
  - Template: "N customers in [city] are looking for [category]. Claim your profile."
  - NEVER includes: consumer names, emails, order details, or any identifying info
  - Batch/coalesce: max one invite per ghost listing per week
- When brand registers and claims: convert ghost to full profile; cease invites

**Acceptance Criteria:**
- [ ] Ghost listings are view-only (no purchase/offer flow)
- [ ] Invites are anonymised: "N customers in [city] want you" only
- [ ] Consumer identity NEVER revealed in invites
- [ ] Same content policy applies to ghost listing content
- [ ] Batch invites (no spam — max one per week per ghost listing)
- [ ] Claimed ghost listing converts to full brand profile
