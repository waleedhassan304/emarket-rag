# WBS — Finance / Payout Ops (Developer Detail)

**Role Code:** `finance_ops`
**Phase:** MVP (core), FF (chargebacks, clawback, float, FX)

---

## WP1: Role Scope

---

### 1.1 Executes Money Only (FIN-00) — MVP

#### Task 1.1.1: Finance RBAC Configuration

**Description:** Configure the finance_ops role with money-execution permissions only — no dispute decisions, no fee/scoring config, no KYC.

**Subtasks:**
- Define `finance_ops` permission group: `execute_refund`, `execute_payout`, `execute_release`, `view_reconciliation`, `manage_chargebacks`
- DENY: `decide_disputes`, `configure_reliability`, `configure_fees`, `review_kyc`
- Enforce: cannot hold `pa_dispute` AND `finance_ops` for the same dispute (separation of duties DB constraint)
- Every money-moving endpoint requires step-up MFA (re-authentication before execution)
- Every execution must reference an upstream authorization (mediator decision, auto-refund trigger, payout schedule)

**Acceptance Criteria:**
- [ ] Finance can execute money movement (release, refund, payout)
- [ ] Finance cannot decide disputes (403)
- [ ] Finance cannot change fee % or reliability weights (403)
- [ ] Step-up MFA required before every money action
- [ ] Every execution links to an upstream authorization record
- [ ] Attempting to hold both dispute + finance roles on same case: blocked at role assignment

---

## WP2: Escrow & Refund Execution

---

### 2.1 Dispute-Resolution Execution (FIN-01) — MVP

#### Task 2.1.1: Settlement Instruction Processing

**Description:** When a Dispute Mediator records a resolution decision, execute the money movement (refund to buyer and/or release to brand).

**Subtasks:**
- Create `SettlementInstruction` model:
  - `dispute` (FK), `decision` (full_refund/partial_refund/deny), `refund_amount_cents` (int), `release_amount_cents` (int)
  - `status` (pending/executing/completed/failed), `idempotency_key` (UUID)
  - `created_by_mediator` (FK), `executed_by_finance` (FK, nullable)
  - `created_at`, `executed_at`
- Create `POST /api/v1/finance/settlements/{instruction_id}/execute/`
  - Auth: finance_ops role + step-up MFA
  - Validate: instruction status = pending; amounts sum to escrow total
  - Execute:
    - If refund: call payment provider refund API (Safepay/Stripe/JazzCash/EasyPaisa)
    - If release: credit brand's payout balance
    - Use idempotency_key to prevent double-execution
  - On success: set status=completed, mark dispute as resolved
  - On failure: set status=failed, keep escrow held, alert
- Retry-safe: resubmitting with same idempotency_key is a no-op if already completed

**Acceptance Criteria:**
- [ ] Execution moves real money (refund to buyer's original method OR release to brand payout balance)
- [ ] Idempotent: same instruction executed twice → money moves exactly once
- [ ] Step-up MFA required before execution
- [ ] Failed execution keeps escrow held (never released to brand on failure)
- [ ] Dispute marked "resolved" ONLY after execution succeeds
- [ ] Finance operator identity recorded on the execution
- [ ] Cannot execute without a mediator's decision (upstream authorization required)

---

### 2.2 Mode-Based Escrow Release (FIN-02) — MVP

#### Task 2.2.1: Automated Escrow Release Engine

**Description:** Implement the system that automatically releases escrow based on fulfilment mode confirmation events.

**Subtasks:**
- Create `EscrowReleaseEngine` service in `common/services/escrow.py`
- Listen to confirmation events:
  - **Consumer one-tap confirm** (Tier 1): release immediately, record `delivery_confirmed_by=consumer`
  - **Brand rider code entry** (Tier 2): release, record `delivery_confirmed_by=rider`
  - **Third-party proof** (Tier 3): START backstop clock, DO NOT release
  - **Pickup code scan**: release, record `collection_confirmed_by=staff`
  - **Food completion**: release on fulfilment/handover confirmation
  - **Dine-in tab close**: capture final amount at close
- Backstop scheduler (Celery periodic task):
  - Physical goods: release at MIN(72h after delivery confirmed, 8 days post-dispatch)
  - Services: release ~24h after completion
  - Check for open disputes → if dispute open, SUSPEND release
- All releases are idempotent (per-order idempotency key)
- Record `release_trigger` on every release (consumer/rider/staff/backstop/auto)

**Acceptance Criteria:**
- [ ] Consumer confirm (Tier 1) releases immediately and overrides brand self-reporting
- [ ] Rider code entry (Tier 2) releases with 72h dispute window
- [ ] Third-party proof (Tier 3) only starts the clock — NEVER releases directly
- [ ] Backstop: 72h after confirmed OR 8d post-dispatch, whichever first
- [ ] Open disputes suspend ALL auto-release timers
- [ ] Each release is idempotent (never double-release)
- [ ] Release trigger provenance recorded for every release

---

#### Task 2.2.2: Seller No-Show Auto-Refund

**Description:** Automatically refund the buyer when a seller fails to fulfil within the fulfilment window.

**Subtasks:**
- Create Celery periodic task `detect_seller_failures`:
  - Query orders where: status NOT in terminal states, created_at + fulfilment_window has passed, no delivery/completion event
  - For each: mark order as `failed_seller_no_show`
  - Auto-refund buyer to original payment method (idempotent, using order's idempotency key)
  - Record `reliability_event` against the brand (feeds scoring, not executed by Finance)
  - Notify buyer of the refund
- Attribution logic: distinguish seller failure from buyer/courier failure
  - Buyer no-show (pickup): NOT a seller failure
  - Courier failure (third-party): NOT a seller failure — flag for review

**Acceptance Criteria:**
- [ ] Seller no-show detected automatically when fulfilment window passes
- [ ] Buyer auto-refunded to original payment method
- [ ] Escrow NEVER released to brand for a failed order
- [ ] Reliability event recorded (brand standing impacted)
- [ ] Buyer standing NEVER impacted by seller failures
- [ ] Attribution distinguishes seller/buyer/courier correctly
- [ ] Idempotent (running twice on same order doesn't double-refund)

---

## WP3: Brand Payouts

---

### 3.1 Execute Brand Payouts (FIN-03) — MVP

#### Task 3.1.1: Scheduled Payout Run

**Description:** Execute brand payouts on schedule, moving released escrow to verified brands' payout accounts.

**Subtasks:**
- Create Celery periodic task `execute_payout_run` (configurable schedule, e.g. daily):
  - Query brands with: verified=true, valid payout method, payout_balance > 0
  - For each eligible brand:
    - Compute: `payout_amount = payout_balance - platform_fee - outstanding_clawbacks - reserve_hold`
    - If payout_amount <= 0: skip (nothing to pay out)
    - Execute transfer to brand's payout account (bank/wallet)
    - Use idempotency key: `payout_{brand_id}_{run_date}`
    - Record in `PayoutTransaction`: brand, amount, currency, method, status, run_date
  - Step-up MFA required to trigger the run
- Settlement currency: brand's configured payout currency (PKR/GBP/USD/AED)
- Platform fee deducted automatically (fee % from env-var, never finance-set)

**Acceptance Criteria:**
- [ ] Only verified brands with valid payout method receive payouts
- [ ] Platform fee correctly deducted (matches configured %)
- [ ] Clawback balance netted against payout
- [ ] Rolling reserve held from each release (FIN-10)
- [ ] Payout is idempotent (same run_date + brand = at most one payout)
- [ ] Step-up MFA required to trigger run
- [ ] Unverified brands or missing payout method: withheld with clear flag
- [ ] Each payout transaction recorded with full audit trail

---

### 3.2 Payout Failure Handling (FIN-04) — MVP

#### Task 3.2.1: Failure Queue & Retry System

**Description:** Detect failed payouts, queue them for retry, and escalate persistent failures.

**Subtasks:**
- On payout execution failure:
  - Record failure reason in `PayoutTransaction.failure_reason`
  - Add to failure queue (`PayoutFailure` model with retry_count, next_retry_at)
- Retry logic:
  - Reuse original idempotency key (prevents double-payment even on ambiguous timeout)
  - Exponential backoff: retry at 1h, 4h, 24h
  - Before retry: reconcile with payment processor (confirm previous attempt didn't actually succeed)
  - Max retries: 3, then escalate to human operator
- For "invalid destination" failures: flag for brand to update their payout method
- Create `GET /api/v1/finance/payout-failures/` — list of failed/pending payouts
- Create `POST /api/v1/finance/payout-failures/{id}/retry/` — manual retry trigger

**Acceptance Criteria:**
- [ ] Failed payouts automatically retry with exponential backoff
- [ ] Idempotency key reuse prevents double-payment
- [ ] Ambiguous outcomes (timeout) reconciled with processor before retry
- [ ] After 3 failures: escalated to human operator (not infinite retry)
- [ ] Invalid destination: brand flagged to update method
- [ ] Finance operator can manually trigger retry with step-up MFA

---

## WP4: Rolling Reserve (FIN-10) — MVP

---

#### Task 4.1.1: Reserve Hold Calculation

**Description:** On each escrow release, hold a configured percentage as rolling reserve to fund potential refunds.

**Subtasks:**
- Add to brand account model: `reserve_rate` (DecimalField, default 0.10 for 10%), `reserve_held_cents` (IntegerField)
- On each escrow release:
  - `reserve_amount = release_amount * brand.reserve_rate`
  - `brand.reserve_held_cents += reserve_amount`
  - `brand.payout_balance += (release_amount - reserve_amount)`
- Higher rate for new/unverified brands (e.g. 15% vs 10% for established)
- Reserve rate configurable by Super Admin (not Finance)
- On Buyer-Protection refund: draw from reserve first, then clawback if reserve insufficient

**Acceptance Criteria:**
- [ ] Every release holds the configured % as reserve
- [ ] Reserve funds Buyer-Protection refunds before clawback kicks in
- [ ] New/unverified brands have higher reserve rate
- [ ] Reserve rate is not Finance-editable (config owned by Super Admin)
- [ ] Brand sees reserve deduction transparently in payout statements

---

#### Task 4.1.2: Reserve Release Scheduler

**Description:** Release held reserve back to brand's payout balance after the configured hold period.

**Subtasks:**
- Add `reserve_release_days` to config (default: 30 days)
- Create Celery periodic task `release_matured_reserves`:
  - Query `ReserveHold` records where `created_at + reserve_release_days <= now()`
  - Check: no open disputes on orders from that period
  - If clear: release to brand payout balance
  - If disputes open: hold until dispute resolves
- Record each reserve release in audit log

**Acceptance Criteria:**
- [ ] Reserve released after configured hold period
- [ ] Open disputes delay reserve release
- [ ] Released reserve appears in brand's next payout
- [ ] Reserve releases are audited

---

## WP5: Reconciliation (FIN-05) — MVP

---

#### Task 5.1.1: Automated Reconciliation Engine

**Description:** Compare the internal escrow ledger against payment processor settlement reports to detect discrepancies.

**Subtasks:**
- Create `ReconciliationRun` model: run_date, status, exceptions_count
- Create Celery task `run_reconciliation(period)`:
  - Fetch internal ledger entries for the period (charges, releases, refunds)
  - Fetch settlement report from payment processors (Stripe/Safepay API)
  - Compare line by line:
    - Match by idempotency_key or transaction reference
    - Flag: missing in processor (expected settlement never arrived)
    - Flag: unexpected in processor (settlement without matching internal record)
    - Flag: amount mismatch
    - Flag: currency mismatch
  - Create `ReconciliationException` records for each discrepancy
  - Alert if exception count > threshold
- Create `GET /api/v1/finance/reconciliation/` — list runs
- Create `GET /api/v1/finance/reconciliation/{run_id}/exceptions/` — list exceptions

**Acceptance Criteria:**
- [ ] Reconciliation runs daily (automated)
- [ ] Discrepancies classified by type (missing, unexpected, mismatch)
- [ ] Exceptions surfaced for human review
- [ ] Corrections route through normal MFA-gated execution (no direct ledger edits)
- [ ] Ledger history is append-only — NEVER rewritten by reconciliation
- [ ] Alert on high exception count
