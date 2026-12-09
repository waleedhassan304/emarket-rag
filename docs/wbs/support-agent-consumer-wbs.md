# WBS — Support Agent (Consumer) (Developer Detail)

**Role Code:** `support_consumer`
**Phase:** MVP (core), FF (vault access)

---

## WP1: Role Scope & PII Controls

---

### 1.1 Assist-Only Scope (SUPC-00) — MVP

#### Task 1.1.1: Consumer Support RBAC

**Description:** Configure support_consumer as assist/escalate-only with ticket-scoped PII access.

**Subtasks:**
- Define `support_consumer` permission group: `view_consumer_tickets`, `assist_consumer`, `escalate_disputes`, `route_data_requests`
- DENY: `execute_money`, `decide_disputes`, `fulfil_erasure`, `view_vault_default`, `browse_consumers_bulk`
- PII access: ONLY through open ticket context (see Task 1.2.1)
- MFA required

**Acceptance Criteria:**
- [ ] Agent can assist and escalate within open tickets
- [ ] Cannot move money, decide disputes, fulfil erasure (403)
- [ ] Cannot browse/search consumers outside ticket context
- [ ] Vault hidden by default (SUPC-06 for explicit grant)

---

### 1.2 Ticket-Scoped PII Access (SUPC-01) — MVP

#### Task 1.2.1: Time-Boxed PII Grant System

**Description:** Grant PII access only within an open ticket, field-minimized, time-boxed, auto-expiring on ticket close.

**Subtasks:**
- Create `TicketPIIGrant` model:
  - `ticket` (FK), `agent` (FK), `granted_fields` (ArrayField of field names)
  - `granted_at`, `expires_at` (ticket close or max 4 hours from grant)
  - `status` (active/expired/revoked)
- On ticket assignment to agent:
  - Auto-create grant for category-relevant fields:
    - Order query: order_status, tracking, delivery_mode
    - Account issue: email (masked last chars), phone (masked)
    - Dispute help: order details, dispute status
  - Additional fields: require explicit reveal action (audited)
- On ticket close: set all grants to expired; agent loses access immediately
- On time-box expiry (4h): grant expires even if ticket still open; agent must re-request
- Denied access: attempting to read non-granted fields → 403 + audit entry

**Acceptance Criteria:**
- [ ] PII accessible ONLY with an active grant on an open ticket
- [ ] Grant auto-expires on ticket close or after 4 hours (whichever first)
- [ ] Additional field reveal requires explicit action (audited)
- [ ] Ticket re-open requires fresh grant (old grants don't resurrect)
- [ ] Two agents on same ticket: each has independent, separately-audited grant
- [ ] No bulk consumer search/browse outside ticket context
- [ ] Every PII access logged: agent, fields, ticket, timestamp

---

## WP2: Order-Status Support

---

### 2.1 "Where Is My Order?" (SUPC-02) — MVP

#### Task 2.1.1: Read-Only Order Status View

**Description:** Allow agent to read consumer's order status and tracking within ticket scope.

**Subtasks:**
- Create `GET /api/v1/support/tickets/{ticket_id}/order-context/`
  - Requires: active PII grant for this ticket
  - Returns: order status (confirmed/preparing/ready/shipped/delivered), mode, escrow state, tracking
  - Escrow state shown: held/released + which trigger would release (per-mode rules)
  - Tracking: 3-step tracker state + courier ETA where available
  - Privacy dials respected (agent sees what consumer permitted)
- Agent CANNOT: advance status, enter codes, release escrow, modify anything
- Vaulted orders: hidden unless consumer granted vault access (SUPC-06)

**Acceptance Criteria:**
- [ ] Agent sees order status read-only within ticket scope
- [ ] Cannot advance status, enter delivery/collection codes, or release escrow
- [ ] Escrow release rules explained (per-mode) but not actionable
- [ ] Vaulted orders hidden without explicit consumer grant
- [ ] Access logged with ticket reference

---

## WP3: Dispute Assistance

---

### 3.1 Assist & Escalate Disputes (SUPC-03) — MVP

#### Task 3.1.1: Dispute Assistance API

**Description:** Help consumers open disputes and escalate to the Dispute Mediator.

**Subtasks:**
- Create `POST /api/v1/support/tickets/{ticket_id}/assist-dispute/`
  - Body: `{ "order_id": str, "reason": str, "description": str }`
  - Creates a dispute on behalf of the consumer (same as C-DIS-01 but via support)
  - Holds escrow + suspends auto-release (same mechanics)
- Help attach evidence: `POST /api/v1/support/tickets/{ticket_id}/assist-dispute/{dispute_id}/evidence/`
  - Agent helps consumer upload photos within ticket context
- Escalate: `POST /api/v1/support/tickets/{ticket_id}/escalate/`
  - Body: `{ "target_role": "dispute_mediator", "context": str }`
  - Links ticket to the dispute case for the Mediator
- Agent CANNOT: decide the dispute, execute refund, or override escrow

**Acceptance Criteria:**
- [ ] Agent can help open a dispute (holds escrow, suspends release)
- [ ] Agent can help attach evidence
- [ ] Agent can escalate to Mediator with ticket linkage
- [ ] Agent CANNOT decide the dispute or move money (403)
- [ ] Consumer pressuring for immediate refund: agent explains process, cannot bypass

---

## WP4: Privacy & Account Support

---

### 4.1 Route GDPR/PDPA (SUPC-04) — MVP

#### Task 4.1.1: Data Request Routing

**Description:** Capture and route data export/erasure requests to Compliance Officer.

**Subtasks:**
- Create `POST /api/v1/support/tickets/{ticket_id}/route-data-request/`
  - Body: `{ "request_type": "export"|"erasure" }`
  - Creates a `DataSubjectRequest` record (CMP-04) linked to the ticket
  - Routes to Compliance Officer (29) queue
  - Agent can communicate process + expected timeline to consumer
- Agent CANNOT execute export or erasure directly (403 on fulfilment endpoints)
- If open orders/disputes block erasure: agent explains why (from the request status)

**Acceptance Criteria:**
- [ ] Request created and routed to Compliance
- [ ] Agent cannot execute export or erasure (403)
- [ ] Open order/dispute blockers explained to consumer
- [ ] Request metadata logged; consumer PII stays ticket-scoped

---

### 4.2 Account Access Issues (SUPC-05) — MVP

#### Task 4.2.1: Safe Recovery Assistance

**Description:** Help with login/access problems without seeing secrets.

**Subtasks:**
- Create `POST /api/v1/support/tickets/{ticket_id}/trigger-recovery/`
  - Actions: `resend_otp`, `initiate_reauth`, `unlock_account`
  - Triggers consumer-verified flows (OTP goes to the consumer, not to the agent)
  - Agent NEVER sees: passwords, OTP codes, secret keys, biometric data, vault contents
- If suspected account takeover: escalate to fraud/security, do NOT perform recovery
- Vault stays sealed unless explicit consumer grant (SUPC-06)

**Acceptance Criteria:**
- [ ] Agent can trigger OTP resend (code goes to consumer, not agent)
- [ ] Agent never sees OTP values, passwords, or secret keys
- [ ] Vault contents remain hidden (even vault existence undisclosed)
- [ ] Suspected takeover: escalation to fraud, not recovery
- [ ] Recovery actions logged with ticket reference

---

### 4.3 Consumer-Granted Vault Access (SUPC-06) — FF

#### Task 4.3.1: Vault Access Grant System

**Description:** Allow consumers to explicitly grant ticket-scoped, time-boxed access to vaulted items for support.

**Subtasks:**
- Create `VaultAccessGrant` model:
  - `consumer` (FK), `ticket` (FK), `agent` (FK)
  - `vault_number` (1 or 2), `granted_items` (ArrayField of order/signal IDs)
  - `granted_at`, `expires_at` (ticket close or max 2 hours)
  - `revoked_at` (nullable), `status` (active/expired/revoked)
- Consumer initiates grant: `POST /api/v1/consumer/vault/grant-support-access/`
  - Body: `{ "ticket_id": str, "vault_number": int, "item_ids": [...] }`
  - Requires consumer authentication (not agent-initiated)
- Agent sees granted items only while grant is active
- On ticket close or grant expiry: access revoked automatically
- Consumer can revoke anytime: `POST /api/v1/consumer/vault/revoke-support-access/{grant_id}/`
- Without active grant: agent cannot tell if a vault even exists (no indication)

**Acceptance Criteria:**
- [ ] Grant is consumer-initiated (agent cannot request it programmatically)
- [ ] Only the specific items granted are visible (not the whole vault)
- [ ] Auto-expires on ticket close or 2-hour time-box
- [ ] Consumer can revoke at any time (immediate effect)
- [ ] Without grant: no indication vault exists (agent sees nothing)
- [ ] Second vault stays sealed even if first vault is granted
- [ ] Vault secret keys/patterns NEVER exposed to agent
- [ ] All grants, accesses, and revocations audit-logged

---

## WP5: Tooling & SLA

---

### 5.1 Ticket Queue + SLA (SUPC-07) — MVP

#### Task 5.1.1: Consumer Support Ticket System

**Description:** Assignable ticket queue with canned responses, escalation paths, and SLA tracking.

**Subtasks:**
- Create `SupportTicket` model:
  - `consumer` (FK), `category` (order_status/dispute/account/privacy/other)
  - `status` (new/open/pending_consumer/escalated/resolved/closed)
  - `assigned_agent` (FK, nullable), `priority` (normal/high)
  - `created_at`, `first_response_at`, `resolved_at`
  - `sla_response_target` (timedelta), `sla_resolution_target` (timedelta)
- Create `GET /api/v1/support/tickets/` — agent queue (assigned to them)
- Create `POST /api/v1/support/tickets/{id}/respond/` — send response to consumer
- Canned responses: `GET /api/v1/support/canned-responses/?category={cat}`
- Escalation: `POST /api/v1/support/tickets/{id}/escalate/`
  - Target: Mediator (26) / Finance (28) / Compliance (29) / Fraud (27)
  - Preserves ticket audit trail
- SLA tracking:
  - Response SLA: time from ticket creation to first agent response
  - Resolution SLA: time from creation to resolution
  - Clock pause: when status = pending_consumer
  - Breach alert: approaching + breached states surfaced
- On ticket close: auto-expire all PII grants for this ticket

**Acceptance Criteria:**
- [ ] Tickets categorized and assignable to agents
- [ ] Canned responses available per category
- [ ] Escalation preserves ticket context + audit trail
- [ ] SLA clock starts on creation; pauses on pending_consumer
- [ ] Breach approaching + breached states visible in queue
- [ ] Ticket close auto-expires all PII grants
- [ ] No bulk consumer lookup outside ticket context
- [ ] Every action (respond, escalate, close) audit-logged
