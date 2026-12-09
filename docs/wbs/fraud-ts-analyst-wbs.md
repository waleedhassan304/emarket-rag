# WBS — Fraud / Trust & Safety Analyst (Developer Detail)

**Role Code:** `pa_fraud`
**Phase:** MVP (core), FF (quality signals)

---

## WP1: Role Scope

---

### 1.1 Flag-and-Investigate Only (FRD-01) — MVP

#### Task 1.1.1: Fraud Analyst RBAC — Flag Not Resolve

**Description:** Configure pa_fraud as investigation-only: can flag and escalate but cannot resolve, suspend, execute money, or edit reliability.

**Subtasks:**
- Define `pa_fraud` permission group: `investigate_fraud`, `flag_cases`, `attach_evidence`, `escalate_cases`, `view_investigation_data`
- DENY: `suspend_brand`, `execute_money`, `decide_disputes`, `edit_reliability`, `resolve_fraud_cases`
- Escalation-only outcome: every enforcement action requires hand-off to authorized owner
- MFA required; step-up for PII unmask

**Acceptance Criteria:**
- [ ] Analyst can investigate, flag, attach evidence, and escalate
- [ ] Analyst CANNOT suspend brands, move money, decide disputes, or edit reliability scores (403)
- [ ] Every enforcement outcome requires escalation to authorized role
- [ ] Denied actions logged in audit
- [ ] Flag never auto-applies penalty (investigation ≠ punishment)

---

### 1.2 Investigation Data Access (FRD-02) — MVP

#### Task 1.2.1: PII-Masked Investigation Data API

**Description:** Provide investigation data with consumer PII masked by default, requiring authorized unmask for specific cases.

**Subtasks:**
- Create `GET /api/v1/fraud/cases/{case_id}/investigation-data/`
  - Returns: offer patterns, order timelines, escrow events, withdrawal history, reliability activity
  - Consumer fields masked: `consumer_name → "***"`, `consumer_email → "c***@***.com"`
- PII Unmask: `POST /api/v1/fraud/cases/{case_id}/unmask-pii/`
  - Body: `{ "fields": ["consumer_name", "consumer_email"], "justification": str }`
  - Requires: step-up MFA + case reference + justification
  - Time-boxed: unmask expires after 1 hour
  - Audit: full logging of what was unmasked, by whom, for which case, justification
- No bulk PII browsing: unmask is per-case, per-field, time-limited
- Buyer reputation NEVER visible as investigation input

**Acceptance Criteria:**
- [ ] Default view: all consumer PII masked
- [ ] Unmask requires step-up MFA + justification + case reference
- [ ] Unmask expires after 1 hour (auto-re-masks)
- [ ] No bulk PII access (must unmask per-case)
- [ ] Buyer reputation never shown as an investigation lever
- [ ] Every unmask logged: field, case, analyst, justification, duration

---

## WP2: Fake Offers

---

### 2.1 Detect & Flag Fake Offers (FRD-03) — MVP

#### Task 2.1.1: Fake Offer Detection System

**Description:** Detect offers that cannot be fulfilled (no real catalog match, no stock, impossible terms) and surface them for investigation.

**Subtasks:**
- Create `FraudCase` model:
  - `case_type` (fake_offer/bait_switch/offer_honor_abuse/reliability_gaming)
  - `target_brand` (FK), `target_offers` (M2M), `evidence` (JSONField)
  - `status` (investigating/flagged/escalated/closed)
  - `assigned_analyst` (FK), `escalated_to` (FK role, nullable)
  - `created_at`, `escalated_at`, `closed_at`
- Detection signals (automated + manual):
  - Offer references a listing that went out-of-stock before offer was sent
  - Offer price below cost (if cost data available)
  - Offer ETA that's physically impossible for the distance
  - Pattern: brand sends offers then withdraws them systematically
- Create `POST /api/v1/fraud/cases/` — manual case creation by analyst
- Create `GET /api/v1/fraud/cases/` — queue of cases (filterable by type/status)
- Flag action: `POST /api/v1/fraud/cases/{case_id}/flag/`
  - Marks as flagged; does NOT remove the offer or penalize the brand
  - Creates an escalation for the authorized role to act

**Acceptance Criteria:**
- [ ] Automated detection surfaces suspicious offers in analyst queue
- [ ] Analyst can manually open investigation cases
- [ ] Flagging does NOT auto-remove the offer or apply penalty
- [ ] Escalation required for removal/penalty (to Super Admin or Content Moderator)
- [ ] Genuine stock-out races distinguishable from deliberate fakes (timeline correlation)
- [ ] All flags and escalations audit-logged

---

## WP3: Bait-and-Switch

---

### 3.1 Detect & Flag Bait-and-Switch (FRD-04) — MVP

#### Task 3.1.1: Bait-and-Switch Pattern Detection

**Description:** Detect cases where delivered items don't match accepted offers, leveraging dispute evidence and delivery confirmation data.

**Subtasks:**
- Detection inputs:
  - Dispute reason = "not_as_described" with photo evidence
  - Delivery confirmed by consumer (Tier 1) who then disputes
  - Pattern: same brand, multiple "not_as_described" disputes in 90 days
- Create detection query: brands with dispute_rate(not_as_described) > threshold in rolling 90d
- Present to analyst with:
  - Original offer listing (what was promised)
  - Dispute evidence (what was delivered)
  - Delivery confirmation timeline (which tier, when)
  - Escrow state (held/released)
- Flag action escalates to: Dispute Mediator (for refund decision) + Super Admin (for potential suspension)
- Analyst never releases or refunds (just investigates and flags)

**Acceptance Criteria:**
- [ ] Automated detection flags brands exceeding "not_as_described" dispute threshold
- [ ] Analyst sees: what was offered vs what was delivered (evidence comparison)
- [ ] Delivery confirmation tier shown (was escrow already released?)
- [ ] Flagging escalates to both Mediator (money decision) and Super Admin (suspension)
- [ ] Analyst CANNOT refund or suspend directly
- [ ] Honest substitutions (buyer accepted) excluded from detection

---

## WP4: Offer-Honor Abuse

---

### 4.1 Detect & Flag Offer-Honor Abuse (FRD-05) — MVP

#### Task 4.1.1: Withdrawal Pattern Detection

**Description:** Detect brands that systematically withdraw offers after winning (post-accept withdrawal pattern).

**Subtasks:**
- Detection query: brands where `withdrawals_after_win / total_wins > threshold` in rolling 90d
- Present to analyst:
  - Withdrawal count vs win count (ratio)
  - Timeline of withdrawals (clustered or spread)
  - Correlation with inventory state (genuine stock-outs vs deliberate)
- Distinguish: systematic abuse vs occasional legitimate correction
  - < 5% withdrawal rate: normal (no flag)
  - 5-15%: monitor (soft flag)
  - > 15%: investigate (hard flag)
- Flag action: escalate for consequences beyond the automatic offer-honor ding
- Analyst CANNOT edit the offer-honor score (platform-computed, recency-weighted)

**Acceptance Criteria:**
- [ ] Brands above threshold auto-surfaced in analyst queue
- [ ] Correlation with inventory shown (genuine vs deliberate)
- [ ] Analyst can open case and investigate pattern
- [ ] Analyst CANNOT edit offer-honor metric
- [ ] Escalation required for consequences (Super Admin for suspension)
- [ ] Occasional corrections (< 5%) don't trigger investigation

---

## WP5: Reliability Gaming

---

### 5.1 Detect & Flag Reliability Gaming (FRD-06) — MVP

#### Task 5.1.1: Gaming Pattern Detection

**Description:** Detect artificial reliability inflation (fake orders, collusive completions, manipulated confirmations).

**Subtasks:**
- Detection signals:
  - Unusual spike in completed orders with very low value (suspicious volume)
  - Same consumer completing many orders with the same brand (collusive ring)
  - Consumer accounts created recently that only transact with one brand
  - Delivery confirmations happening impossibly fast (auto-confirmed bots)
- Surface to analyst:
  - Brand's reliability trajectory (sudden jumps)
  - Associated consumer accounts (anonymized IDs showing patterns)
  - Order value distribution (are suspicious orders all minimum-value?)
- Flag action: escalate to Super Admin (scoring owner) to discount gamed activity
- Analyst CANNOT edit reliability directly

**Acceptance Criteria:**
- [ ] Collusive rings detected (same consumers × same brand, unusual pattern)
- [ ] Sudden reliability spikes correlated with suspicious order patterns
- [ ] Analyst sees patterns without full consumer PII (anonymized IDs unless unmasked)
- [ ] Flagging escalates to scoring owner for discounting
- [ ] Analyst CANNOT directly modify reliability scores
- [ ] Legitimate viral growth (organic) distinguishable from manipulation (confidence signals)

---

## WP6: Quality Signals

---

### 6.1 Aggregate Block-Rate Flag (FRD-07) — FF

#### Task 6.1.1: Block-Rate Quality Monitoring

**Description:** Use aggregate consumer block rates as internal quality signals for investigation (never public, never auto-penalty).

**Subtasks:**
- Create Celery periodic task `compute_block_rates`:
  - For each brand: count unique consumers who blocked them / total unique consumers who interacted
  - If rate > configurable threshold (e.g., > 5% block rate with min 20 interactions): raise internal flag
- Surface in analyst dashboard: brands with elevated block rates
- Flag is INTERNAL only:
  - Never shown to brand
  - Never affects best-match ranking
  - Never applies automatic reliability ding
  - Only triggers investigation queue entry
- Guard against: small sample over-reaction (min interactions required), coordinated blocking attacks

**Acceptance Criteria:**
- [ ] Block rate computed periodically (daily)
- [ ] Brands above threshold surfaced internally
- [ ] NEVER exposed publicly or to the brand
- [ ] NEVER directly alters ranking or reliability
- [ ] Minimum interaction count required (no flag on 2 blocks out of 3 interactions)
- [ ] Coordinated blocking patterns flagged as potential attack (investigate in both directions)

---

## WP7: Audit

---

### 7.1 Audited Flags & Cases (FRD-08) — MVP

#### Task 7.1.1: Comprehensive Fraud Action Audit

**Description:** Ensure every fraud investigation action is written to the immutable audit log.

**Subtasks:**
- On every fraud action, write to `AuditLog`:
  - Case creation: actor, target brand, case_type, created_at
  - Evidence attachment: actor, case, file reference, timestamp
  - PII unmask: actor, fields, case, justification, duration
  - Flag: actor, case, flag_reason, timestamp
  - Escalation: actor, case, target_role, recommendation, timestamp
  - Case closure: actor, case, outcome, timestamp
- Link escalations to downstream outcomes (end-to-end traceability):
  - Fraud flag → Super Admin suspension decision → badge revocation
  - Fraud flag → Mediator refund decision → Finance execution
- All entries append-only; no role can edit or delete

**Acceptance Criteria:**
- [ ] Every fraud action produces an audit entry
- [ ] PII access logged with justification and time window
- [ ] Escalations linked to downstream decisions (traceability chain)
- [ ] Audit log immutable (no edits/deletes by any role)
- [ ] Read-Only Auditor (37) and Compliance (29) can read all entries
- [ ] 5-year retention enforced
