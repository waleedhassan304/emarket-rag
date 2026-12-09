# WBS — Support Agent (Brand) (Developer Detail)

**Role Code:** `support_brand`
**Phase:** MVP (core)

---

## WP1: Role Scope

### 1.1 Brand-Facing Support Only (SPB-00) — MVP

#### Task 1.1.1: Brand Support RBAC

**Description:** Configure support_brand for brand-facing support — explain not edit, no money/disputes/KYC/config.

**Subtasks:**
- Define `support_brand` permission group: `view_brand_tickets`, `assist_brands`, `escalate_issues`, `view_brand_context_readonly`
- DENY: `execute_money`, `decide_disputes`, `review_kyc`, `manage_config`, `edit_reliability`, `edit_reviews`, `edit_offers`
- Ticket-scoped, time-boxed read access to brand's operational context
- MFA required

**Acceptance Criteria:**
- [ ] Agent can view brand context (read-only) and assist within tickets
- [ ] Cannot move money, decide disputes, do KYC, change config, edit reliability/reviews (403)
- [ ] Access is ticket-scoped and time-boxed
- [ ] Can explain platform-computed data but never modify it

---

## WP2: Tiered SLA Queue

### 2.1 Plan-Mapped Support Tiers (SPB-01) — MVP

#### Task 2.1.1: Tiered Queue System

**Description:** Route brand support tickets into tiered queues based on the brand's plan.

**Subtasks:**
- Create `BrandSupportTicket` model:
  - `brand` (FK), `support_tier` (standard/priority/priority_plus)
  - `category` (onboarding/catalog/automation/billing_question/dispute_question/other)
  - `status` (new/open/pending_brand/escalated/resolved/closed)
  - `assigned_agent` (FK), `priority_order` (computed from tier + SLA urgency)
  - `response_sla_target` (timedelta), `resolution_sla_target` (timedelta)
  - `created_at`, `first_response_at`, `resolved_at`
- Tier derivation from brand's current plan:
  - Basic/Grow → Standard (response: 24h, resolution: 72h)
  - Advanced → Priority (response: 4h, resolution: 24h)
  - Plus → Priority+ (response: 1h, resolution: 8h)
- Queue ordering: Priority+ first, then Priority, then Standard; within tier: SLA-urgency first, then oldest

**Acceptance Criteria:**
- [ ] Ticket assigned correct tier from brand's plan automatically
- [ ] SLA targets set per tier
- [ ] Queue orders Priority+ → Priority → Standard
- [ ] Within same tier: most urgent SLA first
- [ ] Plan change updates tier on NEW tickets (existing tickets keep original SLA)
- [ ] Tier assignment audit-logged

---

## WP3: Operational Context

### 3.1 Read-Only Brand Context (SPB-02) — MVP

#### Task 3.1.1: Brand Context API for Support

**Description:** Provide read-only view of brand's orders, offers, catalog, and reliability for troubleshooting.

**Subtasks:**
- Create `GET /api/v1/brand-support/tickets/{ticket_id}/context/`
  - Requires: open ticket assigned to this agent
  - Returns: recent orders (status, amounts), recent offers (wins/losses), catalog summary, reliability breakdown
  - Read-only: no edit actions available
  - Consumer counterpart data: masked to minimum needed for brand-facing issue
- Time-boxed: access revoked on ticket close
- Access logged per ticket

**Acceptance Criteria:**
- [ ] Agent sees brand's operational picture (read-only)
- [ ] Cannot edit orders, offers, catalog, or reliability
- [ ] Consumer data minimized to what brand-facing issue requires
- [ ] Access expires on ticket close
- [ ] No context access without an open, assigned ticket

---

## WP4: Onboarding Assistance

### 4.1 How-To Guidance (SPB-03) — MVP

#### Task 4.1.1: Guidance & Canned Responses

**Description:** Provide how-to assistance within support tickets (guidance, not done-for-you).

**Subtasks:**
- Create canned response library: `GET /api/v1/brand-support/canned-responses/?category={cat}`
  - Categories: onboarding, catalog_setup, automation_howto, plan_explanation, reliability_explanation
- Agent responds within ticket using canned + custom text
- If request exceeds guidance (needs hands-on): `POST /api/v1/brand-support/tickets/{id}/refer-brand-success/`
  - Refers to Brand Success (32) with ticket linkage
- Agent NEVER edits brand config directly

**Acceptance Criteria:**
- [ ] Canned responses available per category
- [ ] Agent guides; never edits brand config
- [ ] Requests needing hands-on work: referred to Brand Success (32)
- [ ] Bug/outage requests: escalated to Engineering (34)
- [ ] Referrals logged with ticket linkage

---

## WP5: Escalation

### 5.1 Escalation Paths (SPB-05) — MVP

#### Task 5.1.1: Multi-Role Escalation API

**Description:** Route issues beyond support scope to the correct owning role with preserved context.

**Subtasks:**
- Create `POST /api/v1/brand-support/tickets/{ticket_id}/escalate/`
  - Body: `{ "target_role": "dispute_mediator"|"fraud_analyst"|"engineering_oncall"|"finance_ops", "context": str }`
  - Links the ticket to the receiving role's queue
  - Ticket stays open until linked case resolves
  - Agent cannot decide, resolve, or execute on behalf of the target role
- Track linked case status: `GET /api/v1/brand-support/tickets/{ticket_id}/escalation-status/`
  - Shows: escalated to whom, current status of linked case

**Acceptance Criteria:**
- [ ] Escalation routes to correct role with ticket linked
- [ ] Ticket stays open until linked case resolved
- [ ] Agent never decides disputes, executes money, or deploys fixes (403)
- [ ] Linked case outcome reflected on ticket (closeable after resolution)
- [ ] All escalations audit-logged with target role

---

## WP6: SLA Tracking

### 6.1 Breach Alerts (SPB-06) — MVP

#### Task 6.1.1: SLA Clock & Alerting

**Description:** Track response and resolution SLA clocks per ticket with breach detection.

**Subtasks:**
- On ticket creation: start response_sla_clock and resolution_sla_clock
- On first agent response: stop response_sla_clock; record met/breached
- On resolution: stop resolution_sla_clock; record met/breached
- Pause: when status = pending_brand (brand's reply awaited)
- Pre-breach warning: alert when < 30 minutes remaining (configurable)
- Breach: flag ticket as breached; surface in queue for priority attention
- Metrics: `GET /api/v1/brand-support/sla-metrics/`
  - Response SLA hit rate, resolution SLA hit rate (per tier)

**Acceptance Criteria:**
- [ ] SLA clocks derived from tier targets
- [ ] Clock pauses on pending_brand status
- [ ] Pre-breach warning surfaced to agent/team
- [ ] Breached tickets flagged for priority handling
- [ ] SLA metrics reportable per tier
- [ ] SLA events audit-logged

---

## WP7: Reliability Explanation

### 7.1 Explain Not Edit (SPB-07) — MVP

#### Task 7.1.1: Read-Only Reliability Explanation

**Description:** Allow agent to view and explain brand's reliability breakdown without editing it.

**Subtasks:**
- Within brand context (SPB-02): reliability breakdown visible
  - Components: fulfilled_rate, on_time_rate, as_described_rate, offer_honor_rate, signal_response_rate
  - Tier and score
  - Improvement guidance (same as brand's own dashboard)
- Agent can explain these to the brand within the ticket response
- Agent CANNOT edit, override, or promise adjustment
- If brand believes an error underlies the score: agent escalates the root cause (not the score itself)

**Acceptance Criteria:**
- [ ] Agent can view full reliability breakdown (read-only)
- [ ] Cannot edit any reliability value (no mutation endpoint available)
- [ ] Can explain clearly to brand what each component means
- [ ] Errors in underlying data: escalated to appropriate role (not directly fixed by support)
- [ ] Confirms offer sending is always free (common brand confusion point)

---

## WP8: Ticket Lifecycle

### 8.1 Lifecycle + Audit (SPB-08) — MVP

#### Task 8.1.1: Ticket Lifecycle & Audit System

**Description:** Complete ticket lifecycle with canned responses, status tracking, and full action auditing.

**Subtasks:**
- Ticket states: new → open → pending_brand → resolved → closed (+ reopen)
- Each transition: recorded with agent, timestamp, reason
- Canned response use: logged per ticket (which template, when)
- Reopen: generates fresh access grant; doesn't resurrect expired grants
- Escalation outcome reflection: when linked case resolves, ticket becomes closeable
- Every action audit-logged (no edits/deletes of audit entries)
- Versioned canned response library (old tickets reference the version used at the time)

**Acceptance Criteria:**
- [ ] Defined lifecycle with valid transitions
- [ ] Every state change audit-logged with actor + timestamp
- [ ] Canned response use tracked per ticket
- [ ] Reopened tickets get fresh context access (not inherited from before close)
- [ ] Escalation outcomes reflected before ticket can close
- [ ] Canned responses versioned (history accurate)
- [ ] Bulk actions produce per-ticket audit entries (not one opaque record)
