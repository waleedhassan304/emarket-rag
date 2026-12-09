# WBS — Brand Staff Role (Developer Detail)

**Role Code:** `brand_staff`
**Phase:** MVP (core)
**Note:** Operational-only, branch-scoped, NO money movement.

---

## WP1: Role Scope & Permissions

---

### 1.1 Operational-Only Scope (BS-ROL-01) — MVP

#### Task 1.1.1: RBAC + RLS Enforcement for Staff

**Description:** Implement the brand_staff role as a strict operational-only subset, with branch scoping enforced at both the application (ABAC) and database (RLS) layers.

**Subtasks:**
- Define `brand_staff` permission group: `view_signals`, `send_offers`, `process_orders`, `update_stock`, `toggle_accepting`
- DENY all money permissions: `issue_refunds`, `manage_billing`, `access_payouts`
- DENY config permissions: `manage_automation`, `manage_catalog_pricing`, `manage_plan`
- Implement branch scoping:
  - `StaffBranchAssignment` model: staff_user FK + branch FK
  - All staff queries filter by assigned branches automatically (QuerySet mixin)
  - RLS policy on relevant tables: `WHERE branch_id IN (staff's assigned branches)`
- Test that staff on Branch A cannot see Branch B's orders/signals

**Acceptance Criteria:**
- [ ] Staff sees only their assigned branch(es) data
- [ ] Money/config endpoints return 403 for staff tokens
- [ ] RLS prevents data leak even if application logic is bypassed
- [ ] Branch reassignment takes effect on next request (no stale cache)
- [ ] Staff assigned to zero branches sees nothing (empty state)

---

#### Task 1.1.2: DB Check Constraint for Money Attributes

**Description:** Add a database-level constraint that prevents money attributes from being assigned to staff rows.

**Subtasks:**
- Add CHECK constraint on `brand_role_grants` table:
  ```sql
  CONSTRAINT no_money_attrs_on_staff CHECK (
    role != 'brand_staff' OR (
      attributes NOT LIKE '%refund%' AND
      attributes NOT LIKE '%billing%' AND
      attributes NOT LIKE '%payout%'
    )
  )
  ```
- Alternatively: use a separate `staff_attributes` allowed list (rider only)
- Generate migration with the constraint
- Application-level validation ALSO prevents it (belt + suspenders)

**Acceptance Criteria:**
- [ ] Attempting to INSERT a staff row with refund/billing/payout attribute fails at DB level
- [ ] Error message clearly says "promote to admin first"
- [ ] The `rider` attribute IS allowed on staff rows
- [ ] Constraint survives a Django migration reset/rebuild

---

#### Task 1.1.3: Rider Attribute — Delivery Code Entry

**Description:** Implement the `rider` staff attribute that permits a brand's own staff to enter the buyer's delivery code in the companion app.

**Subtasks:**
- Add `rider` to allowed staff attributes
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/delivery-code/`
  - Auth: requires staff JWT + `rider` attribute check
  - Body: `{ "delivery_code": str }`
  - Validate: code matches the order's expected delivery code
  - On valid code: release escrow, record `delivery_confirmed_by=rider`
  - On invalid code: reject, keep escrow held
- Non-rider staff attempting this endpoint: 403 "Rider attribute required"

**Acceptance Criteria:**
- [ ] Staff WITH rider attribute can enter delivery codes and release escrow
- [ ] Staff WITHOUT rider attribute get 403
- [ ] Valid code releases escrow immediately; records `delivery_confirmed_by=rider`
- [ ] Invalid code rejected; escrow stays held
- [ ] 72h dispute window remains open after rider-confirmed release
- [ ] Release is audited with staff identity

---

### 1.2 Refund Request Only (BS-ROL-03) — MVP

#### Task 1.2.1: Refund Request Creation API

**Description:** Allow staff to raise a refund request that routes to admin/owner for execution — staff never moves money.

**Subtasks:**
- Create `RefundRequest` model:
  - `order` (FK), `initiating_staff` (FK), `proposed_amount_cents` (IntegerField)
  - `reason_code` (CharField), `evidence` (JSONField, file refs)
  - `status` (pending/approved/rejected/executed), `approver` (FK, nullable)
  - `created_at`, `approved_at`, `executed_at`
- Create `POST /api/v1/brand/{brand_id}/refund-requests/`
  - Auth: staff JWT (money-attribute check NOT required — this is a request, not execution)
  - Body: `{ "order_id": str, "proposed_amount_cents": int, "reason_code": str, "evidence_ids": [...] }`
  - Validate: order belongs to brand; amount <= order escrow
  - Create request with status=`pending`
  - Notify admin/owner with refund attribute
- Staff can view their requests: `GET /api/v1/brand/{brand_id}/refund-requests/?initiated_by=me`

**Acceptance Criteria:**
- [ ] Staff can create a refund request (no money moves)
- [ ] Request routes to admin/owner for approval
- [ ] Staff cannot approve their own request
- [ ] Status visible to requesting staff (pending/approved/rejected)
- [ ] Amount validation prevents requesting more than escrow
- [ ] Above-threshold requests require dual-control on the approval side
- [ ] Entire lifecycle is audit-logged (initiator, approver(s), executor)

---

## WP2: Signal Inbox & Offer Sending

---

### 2.1 Branch-Scoped Signal Inbox (BS-SIG-01) — MVP

#### Task 2.1.1: Staff Signal Inbox API

**Description:** Create the signal inbox endpoint scoped to the staff member's assigned branch(es).

**Subtasks:**
- Create `GET /api/v1/brand/{brand_id}/staff/signals/inbox/`
- Filter: `SignalMatch.objects.filter(brand=brand, branch__in=staff_branches, signal__status='waiting')`
- Return: signal details (item, spec, mode, area, timing) — NO buyer reputation
- WebSocket: `staff_signals.{brand_id}.{user_id}` for real-time arrivals
- Pagination: cursor-based, 20 per page

**Acceptance Criteria:**
- [ ] Only signals matched to staff's assigned branches appear
- [ ] Buyer reputation NEVER shown
- [ ] Real-time new signal push via WebSocket
- [ ] Staff assigned to multiple branches sees signals across exactly those branches
- [ ] Staff assigned to zero branches sees empty inbox

---

### 2.2 Mandatory Response (BS-SIG-04b) — MVP

#### Task 2.2.1: Staff Response Window & Auto-Fire

**Description:** For staff with automation-enabled brands, enforce that window expiry fires the offer automatically.

**Subtasks:**
- When signal matches and brand has `manual_review_delay_mins > 0`:
  - Show signal with countdown timer in staff inbox
  - Staff can: send offer (custom or pre-filled), decline with reason, or let timer expire
  - On timer expiry: auto-fire the pre-configured offer from automation rules
  - Record: response_type = `offer_sent` (whether staff or auto-fire)
- For brands without automation (Basic):
  - Provide limited free monthly automation allowance (configurable, e.g. 50 auto-fires/month)
  - Beyond allowance: staff must respond manually; non-response is recorded

**Acceptance Criteria:**
- [ ] Timer countdown visible to staff on each matched signal
- [ ] Staff response within window overrides auto-fire
- [ ] Window expiry auto-fires offer (response duty never missed)
- [ ] Basic plan brands get limited allowance; beyond that, manual response required
- [ ] Non-response recorded against brand standing (never buyer)

---

## WP3: Order Fulfilment

---

### 3.1 Scan Collection Code — Pickup (BS-ORD-03) — MVP

#### Task 3.1.1: Collection Code Scanning API

**Description:** Create the endpoint for staff to scan/enter the buyer's pickup collection code, which releases escrow.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/collection-scan/`
  - Body: `{ "collection_code": str }`
  - Validate: order mode = pickup; order status = ready; code matches
  - On valid scan:
    - Release escrow to brand
    - Set order status = `collected`
    - Record: `collection_confirmed_by=staff`, `confirming_staff_id`, timestamp
  - On invalid code: 400 "Invalid collection code"
  - Code is single-use (cannot re-scan after successful collection)
- Frontend/PWA: QR code scanner integration OR manual code entry fallback

**Acceptance Criteria:**
- [ ] Valid code on a ready pickup order releases escrow immediately
- [ ] Invalid/expired/already-used code rejected (400)
- [ ] Only works for pickup mode orders (delivery orders: 403)
- [ ] Code is single-use (second scan attempt fails)
- [ ] Release audited with staff identity
- [ ] PWA/native app provides camera-based QR scanning

---

### 3.2 Dine-In Tab Management (BS-ORD-08) — MVP

#### Task 3.2.1: Arrival OTP Entry

**Description:** Allow staff to enter the buyer's arrival OTP to confirm they've arrived (does NOT release funds).

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/dine-in/arrive/`
  - Body: `{ "arrival_otp": str }`
  - Validate: order mode = dine-in; order status = confirmed; OTP matches
  - On valid OTP:
    - Set order status = `arrived`; set `tab_status = open`
    - Record: `arrived_at`, `confirmed_by_staff_id`
    - NO FUND RELEASE (arrival ≠ payment)
  - On invalid OTP: 400 "Invalid arrival code"
- Buyer no-show: if OTP never entered within the hold window → system marks as no-show

**Acceptance Criteria:**
- [ ] Valid OTP transitions order to `arrived` + opens the tab
- [ ] NO funds are released or captured on arrival
- [ ] Invalid OTP rejected; order stays in `confirmed`
- [ ] No-show detection works when OTP is never entered

---

#### Task 3.2.2: Live Tab Line Item Management

**Description:** Allow staff to append line items to the open tab (append-only, no deletion).

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/dine-in/items/`
  - Body: `{ "item_name": str, "amount_cents": int, "quantity": int }`
  - Validate: tab is open (status = arrived + tab_status = open)
  - Append line item to `OrderLineItem` table
  - Check if running total exceeds current authorization → trigger incremental re-auth
  - Push updated total to consumer's live view
- No DELETE endpoint for line items (append-only)
- Consumer-flagged items: `PATCH /api/v1/brand/{brand_id}/orders/{order_id}/dine-in/items/{item_id}/`
  - When consumer flags: staff sees it in real-time; item marked `flagged`

**Acceptance Criteria:**
- [ ] Items append to the same order ID (single order, not multiple)
- [ ] No deletion of existing items (append-only)
- [ ] Running total updated in real-time for consumer
- [ ] Incremental re-auth triggered when total exceeds authorization
- [ ] Failed re-auth blocks further additions (notifies staff)
- [ ] Consumer-flagged items visible to staff immediately

---

#### Task 3.2.3: Tab Close & Settlement Confirmation

**Description:** Allow staff to close the tab and confirm in-person settlement.

**Subtasks:**
- Create `POST /api/v1/brand/{brand_id}/orders/{order_id}/dine-in/close/`
  - Body: `{ "settlement_components": [{ "type": "pulse_balance"|"cash"|"card_in_person", "amount_cents": int }] }`
  - Validate: tab is open; settlement total = tab total minus flagged items
  - On close:
    - Set tab_status = `closing`
    - Capture final amount (total minus flagged) against the pre-authorization
    - Record settlement components
    - Release remaining hold ONLY after staff confirms settlement
  - Staff cannot execute a refund if overpaid — raises a refund request (BS-ROL-03)
- Auto-close: SchedulerService closes the tab ~2h after arrival if staff hasn't closed it
  - Captures the running total minus flagged items

**Acceptance Criteria:**
- [ ] Close captures final total minus flagged items
- [ ] Split-tender settlement recorded (multiple payment types)
- [ ] Hold released ONLY after staff confirms settlement
- [ ] If settlement never confirmed: backstop captures against the hold
- [ ] Auto-close at ~2h if staff doesn't close manually
- [ ] Staff CANNOT execute refunds (raises request only)
- [ ] All actions audited with staff identity

---

## WP4: Notifications

---

### 5.1 Push for New Signals (BS-NOT-01) — MVP

#### Task 5.1.1: Staff Push Notification Setup

**Description:** Send push notifications to staff when new matched signals arrive for their branch.

**Subtasks:**
- Integrate FCM (Firebase Cloud Messaging) for staff PWA/mobile
- On new signal match for a branch: push to all active staff assigned to that branch
- Notification content: "New signal in your inbox: {item category}" — NO buyer reputation
- Deep-link to signal detail in the staff app
- Rate-limit: batch/coalesce if > 5 signals arrive in 30 seconds
- Respect notification preferences (staff can mute categories)

**Acceptance Criteria:**
- [ ] Staff receives push within 5 seconds of signal match
- [ ] Content never includes buyer reputation
- [ ] Deep-link opens the correct signal in the app
- [ ] Burst coalescing prevents notification spam
- [ ] Push permission denied gracefully (in-app inbox still works)
- [ ] Branch-scoped: staff only gets pushes for their assigned branches

---

## Surface Note

**PWA/Native Requirement:** Staff features (push notifications BS-NOT-01, QR scanning BS-ORD-03, dine-in tab management BS-ORD-08) require either a Progressive Web App with push + camera access, or a native staff app. This must be resolved architecturally before build. The full brand portal (owner/admin) is web-first.
