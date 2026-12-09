# WBS — Data Analyst (Developer Detail)

**Role Code:** `data_analyst`
**Phase:** MVP (core), FF (cohorts, export, tooling)

---

## WP1: Role Scope & PII Minimization

### 1.1 Aggregate-Only Access (DA-00) — MVP

#### Task 1.1.1: Governed Analytics Layer

**Description:** Create a de-identified analytics dataset that the Data Analyst queries instead of production PII tables.

**Subtasks:**
- Create `analytics` schema/materialized views sourcing from production but:
  - Consumer fields: hashed IDs (no names, emails, phones, addresses)
  - Brand fields: brand_id visible (public entity), no owner PII
  - Order fields: amounts, dates, modes, statuses (no consumer contact)
- RBAC: `data_analyst` group can query ONLY the analytics schema
  - Production tables: DENY SELECT for this role (DB-level)
- k-anonymity enforcement layer:
  - Every query result checked: if any cell's underlying unique entity count < k (configurable, default 5), suppress that cell
  - Return "insufficient data" instead of the raw value
- MFA required for sign-in

**Acceptance Criteria:**
- [ ] Analyst cannot SELECT from production PII tables (DB permission denied)
- [ ] Analytics schema contains only de-identified/aggregate data
- [ ] k-anonymity suppression applied on every query result
- [ ] Single-entity aggregates (one brand in an area) suppressed
- [ ] Composition attacks blocked (combining filters cannot narrow below k)
- [ ] Zero vs suppressed: "insufficient data" shown (never indicates a small non-zero exists)

---

## WP2: Marketplace Analytics

### 2.1 Aggregate Marketplace Metrics (DA-01) — MVP

#### Task 2.1.1: Marketplace Analytics API

**Description:** Provide aggregate signals/offers/orders/revenue/disputes time series.

**Subtasks:**
- Create `GET /api/v1/analytics/marketplace/`
  - Params: `date_from`, `date_to`, `area` (optional), `vertical` (optional), `granularity` (daily/weekly/monthly)
  - Returns: `{ "signals_count": N, "offers_count": N, "orders_count": N, "revenue_cents": N, "disputes_count": N }`
  - All computed from de-identified analytics dataset
  - k-anonymity applied per cell (if filtered area+vertical has < 5 consumers → suppress)
- Reliability metrics: if included, always labelled as "platform-computed" (distinct from rating)
- No individual consumer or brand's private data exposed
- Large date ranges: async computation (return 202 + poll endpoint)

**Acceptance Criteria:**
- [ ] Returns aggregate totals and time series
- [ ] k-anonymity suppression active on narrow filters
- [ ] Reliability labelled as platform-computed (never confused with public rating)
- [ ] No individual consumer identifiable
- [ ] No competing brand's individual pricing visible
- [ ] Large ranges handled async

---

## WP3: Health & Demand Analysis

### 3.1 Marketplace Health (DA-02) — MVP

#### Task 3.1.1: Supply/Demand Balance API

**Description:** Present aggregate supply/demand balance, response times, and dispute rates for market health analysis.

**Subtasks:**
- Create `GET /api/v1/analytics/health/`
  - Returns per area/vertical: supply (active brands), demand (signal count), balance ratio
  - Response time distribution (time from signal to first offer, aggregated)
  - Dispute rate: disputes / completed orders (aggregate)
- Low-sample indicator: if area/vertical has too few data points → flag "low confidence"
- Analytics NEVER influence matching (observation only)

**Acceptance Criteria:**
- [ ] Supply/demand ratio visible per area and vertical
- [ ] Response time presented as distribution (p50/p90/p99)
- [ ] Low-confidence flag for thin markets
- [ ] Observation only — no path from analytics to matching engine influence
- [ ] k-anonymity suppression on narrow segments

---

## WP4: Cohort & Funnel

### 4.1 Cohort/Funnel/Retention (DA-03) — FF

#### Task 4.1.1: Funnel & Cohort Engine

**Description:** Build aggregate funnel (signal → offer → order) and cohort retention analysis.

**Subtasks:**
- Create `GET /api/v1/analytics/funnel/`
  - Returns: conversion rates at each stage (signals → matched → offered → accepted → completed)
  - Filterable by: vertical, area, period
  - k-anonymity at each funnel step (suppress if group < k)
- Create `GET /api/v1/analytics/cohorts/`
  - Define cohort by: join_week, area, vertical
  - Returns: retention curve (% active in week 1, 2, 3... N)
  - Suppress cohort if it shrinks below k at any point
- No drill-down to individual records from any funnel/cohort view

**Acceptance Criteria:**
- [ ] Funnel shows aggregate conversion at each marketplace stage
- [ ] Cohorts trackable by join period, area, vertical
- [ ] k-anonymity enforced at every level (cohorts, steps, filters)
- [ ] Cannot drill down to individual consumer or brand
- [ ] Cohort tail suppressed when group shrinks below k

---

## WP5: Anonymization Guarantees

### 5.1 Low-Count Suppression Engine (DA-04) — MVP

#### Task 5.1.1: k-Anonymity Enforcement Layer

**Description:** Build the suppression layer that prevents any query from returning individually-identifiable data.

**Subtasks:**
- Create `rag_service/analytics/suppression.py` (or `common/analytics/suppression.py`)
- Input: any query result set with a `group_count` per cell
- Logic: if `group_count < k_threshold` → replace value with `null` and flag `"suppressed": true`
- Composition protection: track filters applied; if cumulative filter narrows to < k → suppress entire result
- Differencing protection: cache recent query results; if a new query minus a previous query isolates < k → block
- Threshold: configurable by Super Admin/Compliance (default k=5); NOT editable by data_analyst role
- Apply identically to: dashboards, ad-hoc queries, exports

**Acceptance Criteria:**
- [ ] Any cell with < k underlying entities suppressed (never shown as raw value)
- [ ] Composition attacks detected and blocked (multi-filter narrowing)
- [ ] Zero and suppressed are distinguishable from "truly zero" (no privacy leak)
- [ ] Threshold configurable (not by analyst); default k=5
- [ ] Applied consistently across all output surfaces (dashboard, query, export)
- [ ] Suppression attempts logged in audit

---

## WP6: Export & Tooling

### 6.1 Export Aggregate Datasets (DA-05) — FF

#### Task 6.1.1: Aggregate Data Export API

**Description:** Allow analyst to export query results with the same suppression as on-screen.

**Subtasks:**
- Create `POST /api/v1/analytics/export/`
  - Body: `{ "query_ref": str (saved query ID), "format": "csv"|"json" }`
  - Generates export from the analytics layer with k-anonymity applied
  - Large exports: async (return 202 + download link when ready)
  - Every export: access-controlled artifact with 7-day expiry
  - Provenance labels included in export (platform-computed vs brand-supplied per field)
- NO raw PII in any export (guaranteed by the governed layer)

**Acceptance Criteria:**
- [ ] Exports contain only aggregate, de-identified data
- [ ] Same k-anonymity suppression as on-screen views
- [ ] No raw PII possible (governed layer enforces)
- [ ] Large exports async with download link
- [ ] Every export logged: analyst, scope, timestamp
- [ ] Provenance labels (platform-computed/brand-supplied) in export

---

### 6.2 Query Tooling (DA-06) — FF

#### Task 6.2.1: Governed Query Interface

**Description:** Provide a query tool that routes through the governed analytics layer only.

**Subtasks:**
- Create SQL/query interface bound to analytics schema only
  - Cannot reference production PII tables (DB role prevents it)
  - Aggregate-only semantics: queries returning individual rows rejected
- Dashboard builder: save and share dashboards (still governed)
- Saved dashboards: re-evaluate suppression on each render (underlying data may change)
- Expensive queries: async execution with result caching

**Acceptance Criteria:**
- [ ] Query tool routes to governed layer only (cannot query production PII)
- [ ] Queries attempting to return individual records rejected
- [ ] Saved dashboards re-suppress on render if data changed
- [ ] Expensive queries run async
- [ ] Shared dashboards respect viewer's role (same suppression regardless of viewer)
