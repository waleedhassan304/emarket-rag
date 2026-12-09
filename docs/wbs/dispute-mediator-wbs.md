# WBS — Dispute Mediator (Developer Detail)

**Role Code:** `pa_dispute`
**Phase:** MVP (core), FF (tooling)

---

## WP1: Role Scope & Separation of Duties

---

### 1.1 Decides but Does Not Execute (DM-SCOPE-01) — MVP

#### Task 1.1.1: Mediator RBAC with Duties Separation

**Description:** Configure the pa_dispute role to permit only mediation decisions — structurally bar money execution and scoring config.

**Subtasks:**
- Define `pa_dispute` permission group: `view_disputes`, `mediate_disputes`, `decide_disputes`, `view_order_context`
- DENY: `execute_refund`, `execute_release`, `execute_payout`, `configure_reliability`, `configure_fees`
- DB constraint: same user cannot hold `pa_dispute` + `finance_ops` for the same dispute case
- Attempted money execution → 403 + audit entry of denied action
- Reliability config visible as READ-ONLY context (mediator can see weights but not change them)

**Acceptance Criteria:**
- [ ] Mediator can view disputes, review evidence, and record decisions
- [ ] Mediator cannot execute refunds/releases/payouts (403)
- [ ] Mediator cannot change reliability weights or fee config (403)
- [ ] Cannot hold both mediator + finance roles for same dispute
- [ ] Reliability config readable as context for informed decisions
- [ ] Every denied action logged in audit

---

## WP2: Dispute Mediation

---

### 2.1 Mediate with Both-Party Evidence (DM-MED-01) — MVP

#### Task 2.1.1: Dispute Case Presentation API

**Description:** Create the mediator's view of a dispute case with both parties' evidence and order context.

**Subtasks:**
- Create `GET /api/v1/mediation/disputes/` — queue of disputes ready for mediation
  - Filter: status = evidence_submitted (both parties have responded)
  - Sort: SLA urgency (oldest first within the 72h promise)
- Create `GET /api/v1/mediation/disputes/{dispute_id}/`
  - Returns:
    - Consumer's evidence (photos, description, reason)
    - Brand's evidence (photos, notes, delivery proof)
    - Submission timestamps for both parties
    - Escrow status: held, amount, suspension of auto-release confirmed
    - Order context (mode, timeline, confirmation tier — see DM-MED-02)
  - EXCLUDES: buyer reputation/standing/tier (NEVER a mediation input)
- Where one party hasn't submitted evidence within window:
  - Show: "Consumer/Brand evidence: not submitted (window expired)"
  - Allow mediator to proceed on available record per policy

**Acceptance Criteria:**
- [ ] Both parties' evidence presented side-by-side with timestamps
- [ ] Escrow confirmed held and auto-release confirmed suspended
- [ ] Buyer reputation NEVER visible anywhere in the mediation view
- [ ] Missing evidence from one party flagged but mediation can proceed
- [ ] SLA urgency (72h promise) visible — older disputes surface first
- [ ] Mediator's access to dispute logged in audit

---

### 2.2 Review Order Context (DM-MED-02) — MVP

#### Task 2.2.1: Order Context Surfacing for Mediation

**Description:** Surface the factual order mechanics (mode, timeline, which confirmation tier, tracking) alongside evidence.

**Subtasks:**
- Within `GET /api/v1/mediation/disputes/{dispute_id}/` include `order_context`:
  - `mode`: food/physical/services/dine_in/pickup
  - `timeline`: array of events with timestamps (order created, status changes, shipping, delivery events)
  - `confirmation_tier`: which tier confirmed delivery (consumer/rider/third_party/backstop/none_yet)
  - `confirmation_timestamp`: when the confirming event occurred
  - `tracking_status`: carrier tracking state if available
  - `escrow_state`: held/released/refunded + the trigger that would normally release
  - `backstop_info`: when auto-release would fire (if dispute weren't open)
- For pickup: whether the brand code-scan occurred
- For dine-in: tab status, flagged items, settlement state
- NO buyer reputation in context

**Acceptance Criteria:**
- [ ] Mode and timeline clearly show what happened chronologically
- [ ] Which confirmation tier confirmed (or that none has yet) is explicit
- [ ] Mediator can determine: was delivery genuinely confirmed? By whom? When?
- [ ] Tracking status shows carrier data where available
- [ ] Backstop timing shown (what WOULD happen if dispute weren't open)
- [ ] No buyer reputation anywhere in context

---

## WP3: Resolution Decision & Hand-off

---

### 3.1 Issue Resolution Decision (DM-DEC-01) — MVP

#### Task 3.1.1: Decision Recording API

**Description:** Allow mediator to record their resolution decision (full refund, partial refund, or deny) with rationale.

**Subtasks:**
- Create `POST /api/v1/mediation/disputes/{dispute_id}/decide/`
  - Body: `{ "decision": "full_refund"|"partial_refund"|"deny", "refund_amount_cents": int (for partial), "rationale": str }`
  - Requires step-up MFA
  - Validation:
    - For partial_refund: `refund_amount_cents` required, must be > 0 and <= escrow total
    - For full_refund: refund_amount = escrow total (auto-set)
    - For deny: release_amount = escrow total (auto-set)
    - `rationale` required (min 20 chars)
  - On decision:
    - Set dispute status = `decision_recorded`
    - Create `SettlementInstruction` for Finance (FIN-01)
    - DO NOT mark dispute as "resolved" yet (only after Finance executes)
    - DO NOT move any money under mediator's identity
  - Notify both parties that a decision has been made

**Acceptance Criteria:**
- [ ] Decision recorded with rationale
- [ ] Step-up MFA required
- [ ] Partial refund: amount specified and validated against escrow total
- [ ] Settlement instruction created for Finance role (hand-off)
- [ ] Dispute NOT marked "resolved" at decision time (pending execution)
- [ ] No money moves under the mediator's identity
- [ ] Both parties notified of the decision outcome

---

### 3.2 Hand Off to Finance (DM-DEC-02) — MVP

#### Task 3.2.1: Settlement Instruction Hand-off

**Description:** Automatically create the settlement instruction that Finance will execute, and give mediator read-only visibility.

**Subtasks:**
- On decision recording (Task 3.1.1), automatically create `SettlementInstruction`:
  - Links to: dispute, decision, refund_amount, release_amount
  - Status: `pending_execution`
  - Idempotency_key: generated (UUID)
- Mediator visibility:
  - Create `GET /api/v1/mediation/disputes/{dispute_id}/settlement-status/`
  - Returns: instruction status (pending/executing/completed/failed)
  - Read-only: mediator can see but not trigger execution
- When Finance completes execution:
  - Update dispute status = `resolved`
  - Record settled amounts + Finance operator identity
- When Finance fails:
  - Dispute stays pending; escrow stays held
  - Alert mediator of failure (informational only)

**Acceptance Criteria:**
- [ ] Settlement instruction auto-created on decision
- [ ] Mediator has read-only visibility on execution status
- [ ] Mediator cannot trigger execution (no execute button/endpoint)
- [ ] Dispute only "resolved" after Finance confirms money moved
- [ ] Failed execution: escrow held, dispute pending, mediator informed
- [ ] Full audit trail: mediator decision → instruction → Finance execution

---

## WP4: Mediation Tooling

---

### 4.1 Templates, Escalation, SLA (DM-TOOL-01) — FF

#### Task 4.1.1: Response Templates

**Description:** Provide reusable response templates for common resolution types.

**Subtasks:**
- Create `MediationTemplate` model: `name`, `decision_type`, `rationale_template`, `version`
- Pre-populate: "Full refund — item not received", "Partial refund — item damaged", "Denied — item as described"
- Mediator can select a template and customize the rationale
- Templates are versioned and audited on change

**Acceptance Criteria:**
- [ ] Templates available for common resolution types
- [ ] Mediator can customize template text before recording decision
- [ ] Template use logged in audit (which template, what customization)
- [ ] Templates versioned (old decisions reference the version used)

---

#### Task 4.1.2: SLA Tracking

**Description:** Track the "make it right within 72h" SLA per dispute and surface breaches.

**Subtasks:**
- Compute SLA clock: starts when dispute is opened, target = 72 hours
- Pause clock: when waiting for party evidence (evidence_pending state)
- Surface to mediator: time remaining, approaching-breach warning, breached state
- Create `GET /api/v1/mediation/disputes/?sla_status=approaching_breach`
- Alert when SLA breached (escalation to senior mediator or team lead)

**Acceptance Criteria:**
- [ ] 72h SLA clock starts on dispute open
- [ ] Clock pauses during evidence-pending state
- [ ] Approaching-breach (< 8h remaining) highlighted in queue
- [ ] Breached disputes flagged and escalatable
- [ ] SLA metrics trackable for reporting

---

#### Task 4.1.3: Escalation for Complex Cases

**Description:** Provide escalation paths for complex or high-value disputes.

**Subtasks:**
- Create `POST /api/v1/mediation/disputes/{dispute_id}/escalate/`
  - Body: `{ "reason": str, "escalation_type": "senior_mediator"|"review_board" }`
  - Marks dispute for higher-level review
  - Preserves all evidence and context for the escalated reviewer
- Escalation criteria (suggested, not enforced):
  - Value > configured threshold
  - Conflicting equally-plausible evidence
  - Repeat dispute from same brand (pattern)

**Acceptance Criteria:**
- [ ] Mediator can escalate with a reason
- [ ] Escalated dispute routes to senior reviewer queue
- [ ] All evidence/context preserved through escalation
- [ ] Escalation does not execute money or bypass separation of duties
- [ ] Escalation logged in audit
