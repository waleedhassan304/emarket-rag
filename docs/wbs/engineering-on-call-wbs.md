# WBS — Engineering On-Call (Developer Detail)

**Role Code:** `eng_oncall`
**Phase:** MVP (core), FF (cross-role coordination)

---

## WP1: Role Scope

### 1.1 Operational Only (ENG-00) — MVP

#### Task 1.1.1: On-Call RBAC Configuration

**Description:** Define eng_oncall as operational incident response only — no business decisions.

**Subtasks:**
- Define `eng_oncall` permission group: `view_system_health`, `toggle_feature_flags`, `invoke_break_glass`, `manage_incidents`, `view_config_readonly`
- DENY: `decide_disputes`, `execute_money_business`, `review_kyc`, `configure_reliability`, `change_fees`
- Fee change is always a deploy (env-var); on-call cannot alter it even during incident
- MFA required; break-glass has additional controls (ENG-05)

**Acceptance Criteria:**
- [ ] On-call can toggle feature flags and invoke break-glass
- [ ] Cannot decide disputes, execute business money, review KYC, or change scoring/fees (403)
- [ ] Fee % unreachable from any on-call surface
- [ ] Kill switches and break-glass are containment, not business decisions

---

## WP2: P1 Alerting & Triage

### 2.1 Receive & Triage Alerts (ENG-01) — MVP

#### Task 2.1.1: P1 Alert Routing System

**Description:** Route P1 alerts to the active on-call responder with triage capabilities.

**Subtasks:**
- Create `Alert` model: `type` (payment_failure/dlq_growth/health_check), `metric_value`, `threshold`, `fired_at`, `acknowledged_at`, `acknowledged_by`
- Alert triggers (from monitoring):
  - Payment failure rate > 5% in 5-minute window
  - DLQ message count growth > 100 in 5 minutes
  - Service liveness/readiness probe failure (2 consecutive)
- Routing: PagerDuty/Opsgenie integration → active on-call responder
- Triage actions: `POST /api/v1/oncall/alerts/{id}/acknowledge/`, `/escalate/`, `/false-positive/`
- Auto-escalate if not acknowledged within 5 minutes
- Correlated alerts: group related alerts (same root cause) into single incident

**Acceptance Criteria:**
- [ ] P1 conditions trigger alert to active on-call within 30 seconds
- [ ] Non-acknowledged alerts auto-escalate after 5 minutes
- [ ] Triage classifies without changing business state
- [ ] Correlated alerts grouped (payment failure + DLQ growth = one incident)
- [ ] Alert storms batched (not 100 separate pages)

---

## WP3: Feature-Flag Kill Switches

### 3.1 Pull Kill Switches (ENG-02) — MVP

#### Task 3.1.1: Kill Switch API

**Description:** Allow on-call to disable features instantly during incidents without a code deploy.

**Subtasks:**
- Create `FeatureFlag` model: `name`, `status` (enabled/disabled), `toggled_by`, `toggled_at`, `incident_ref`, `reason`
- Pre-defined flags:
  - `offer_automation_enabled`: disable all auto-offers platform-wide
  - `payment_rail_{provider}_enabled`: pause a specific payment provider
  - `maintenance_mode`: block all consumer-facing writes
- Create `POST /api/v1/oncall/feature-flags/{flag_name}/toggle/`
  - Body: `{ "status": "disabled", "incident_id": str, "reason": str }`
  - Requires incident reference + reason
  - Takes effect immediately (read flag from Redis/cache, not DB on every request)
- Re-enable: same endpoint with status=enabled
- NOT available via this surface: fee %, reliability weights, plan gates (those are Super Admin config)

**Acceptance Criteria:**
- [ ] Kill switch takes effect within 1 second (cached flag check)
- [ ] Requires incident reference and reason
- [ ] Cannot toggle fee/reliability/plan config (403)
- [ ] Toggle and restoration both logged with incident reference
- [ ] Pausing a payment rail fails-safe (in-flight transactions handled gracefully)

---

## WP4: Incident Lifecycle

### 4.1 Incident Management (ENG-03) — MVP

#### Task 4.1.1: Incident Lifecycle API

**Description:** Drive incidents through acknowledge → mitigate → resolve with mandatory post-incident record.

**Subtasks:**
- Create `Incident` model: `title`, `severity` (P1/P2), `status` (active/mitigated/resolved), `owner` (FK), `created_from_alert` (FK), `mitigated_at`, `resolved_at`, `post_incident_summary`, `root_cause`, `actions_taken` (JSONField)
- Create `POST /api/v1/oncall/incidents/` — create (or auto-create from acknowledged alert)
- Create `PATCH /api/v1/oncall/incidents/{id}/` — update status/owner
- Resolution requires: `post_incident_summary` + `actions_taken` (mandatory before close)
- Link kill-switch toggles and break-glass sessions to the incident
- Flag on resolve: if any kill switch is still active, warn "Outstanding kill switch"

**Acceptance Criteria:**
- [ ] Every P1 has a single accountable owner
- [ ] Cannot resolve without post-incident summary
- [ ] Kill switches and break-glass linked to incident
- [ ] Outstanding kill switches flagged at resolution
- [ ] Ownership handoff between rotation changes logged
- [ ] Full lifecycle audit-logged

---

## WP5: System Health Monitoring

### 5.1 Health Dashboards (ENG-04) — MVP

#### Task 5.1.1: Operational Health API

**Description:** Real-time health dashboard showing liveness, queues, and error rates.

**Subtasks:**
- Create `GET /api/v1/oncall/health/` — aggregate system health snapshot
  - Returns: per-service liveness/readiness status, queue depths, DLQ counts, error rates (5min window), payment failure rate
- Data sources: Kubernetes probes, Redis queue lengths, Celery inspect, payment provider dashboards
- Refresh: every 30 seconds (polling) or WebSocket for real-time
- Drill-down: `GET /api/v1/oncall/health/{service}/` — specific service detail
- NO consumer/brand PII in health data; NO business analytics

**Acceptance Criteria:**
- [ ] Dashboard shows all service health in near-real-time
- [ ] No row-level PII visible
- [ ] P1 threshold metrics visually flagged
- [ ] Read-only (no state changes from viewing)
- [ ] Degrades gracefully if monitoring itself is impaired

---

## WP6: Break-Glass

### 6.1 Time-Boxed Break-Glass (ENG-05) — MVP

#### Task 6.1.1: Break-Glass Session System

**Description:** Grant temporary elevated access during incidents with heavy auditing and auto-revocation.

**Subtasks:**
- Create `BreakGlassSession` model: `responder` (FK), `incident` (FK), `justification`, `granted_at`, `expires_at` (max 2h), `revoked_at`, `elevated_permissions` (JSONField), `status`
- Create `POST /api/v1/oncall/break-glass/invoke/`
  - Requires: step-up MFA + incident reference + justification + duration (max 120 min)
  - Alert all super admins in real-time (Slack/email/push)
  - Grant temporary elevated permissions (e.g., access to all config read-only, reset stuck processes)
  - NEVER grants: dispute decisions, business money execution, fee changes
- Auto-revoke: Celery delayed task at `expires_at`
- Early revoke: `POST /api/v1/oncall/break-glass/{session_id}/revoke/`
- Every action during session tagged in audit: `{ "break_glass_session": session_id }`

**Acceptance Criteria:**
- [ ] Requires incident + justification + MFA
- [ ] All super admins alerted immediately
- [ ] Auto-expires (never becomes standing privilege)
- [ ] Cannot grant business decision powers
- [ ] Every action during session tagged with session ID in audit
- [ ] Unused sessions still logged and expired

---

## WP7: System Service Actors

### 7.1 MatchingService (ENG-07) — MVP

#### Task 7.1.1: whyDidIMatch Diagnostic

**Description:** Provide a brand-facing diagnostic explaining why a signal was or was not matched to them.

**Subtasks:**
- Create `GET /api/v1/matching/diagnostic/{signal_id}/?brand_id={brand_id}`
  - Returns: `{ "matched": bool, "reason": str, "matched_listing_id": str, "qualification_checks": {...}, "config_snapshot_at": timestamp }`
  - If matched: which listing, which checks passed (stock, hours, capacity, mode, range)
  - If NOT matched: which check failed
  - Config snapshot: the configuration state used at routing time
- For appeal path: if routing used stale config → classify as platform-side miss → reverse penalty
- NEVER expose consumer identity or standing through diagnostic
- Audit-log diagnostic access

**Acceptance Criteria:**
- [ ] Brand can understand exactly why they did/didn't receive a signal
- [ ] Config snapshot preserved for appeal window (7 days)
- [ ] Stale-config mis-routing identified and penalty reversible
- [ ] No consumer identity or reputation leaked
- [ ] Diagnostic accessible via brand portal (admin/owner)

---

### 7.2 SchedulerService (ENG-08) — MVP

#### Task 7.2.1: Autonomous Job Accountability

**Description:** Ensure all scheduled jobs are audit-logged with alerting and dry-run mode.

**Subtasks:**
- Every scheduled job writes to `ScheduledJobExecution` model:
  - `job_type`, `triggered_at`, `completed_at`, `status` (success/failure), `records_affected`, `dry_run` (bool)
- Jobs covered: intent activation (C-SIG-11), offer expiry, nightly hard-delete, dine-in auto-close, seller-fail detection
- Dry-run mode: `POST /api/v1/oncall/scheduler/dry-run/{job_type}/`
  - Simulates execution without side effects; returns what WOULD happen
- Alert on failure: notify SchedulerService owner (on-call rotation)
- Recovery: detect missed jobs (expected_run_time < now without a corresponding execution) → auto-run

**Acceptance Criteria:**
- [ ] Every job execution logged (type, time, affected records, status)
- [ ] Dry-run available for every job type (no side effects)
- [ ] Failures alert immediately
- [ ] Missed jobs detected and recovered on next cycle
- [ ] Seller-fail detection/attribution is a scheduled job (triggers Finance FIN-02)
