# WBS — RAG Recommendation Pipeline (Developer Detail)

**System:** RAG-based Recommendation Engine
**Vector Store:** Google Vertex AI Vector Store (Matching Engine)
**Ingestion Method:** Batch
**Phase:** MVP (core pipeline), FF (advanced features)

---

## Overview

The RAG recommendation system provides:
1. **Consumer recommendations** — best-match offer/product suggestions
2. **Brand intelligence** — catalog gap suggestions, demand patterns

All data sourced internally from Pulse DB, indexed into Google Vertex AI Vector Store via batch pipelines.

---

## WP1: Data Extraction Layer

---

### 1.1 Consumer Signal Data Extraction — MVP

#### Task 1.1.1: Consumer Behavioral Data Extractor

**Description:** Build a Django management command / Celery task that extracts consumer behavioral data from the Pulse database, strips PII, and outputs structured records ready for embedding.

**Subtasks:**
- Create `rag_service/extractors/consumer_extractor.py`
- Query `Signal` table: aggregate per-consumer signal history (items, specs, modes, areas, timestamps)
- Query `Order` table: completed orders (categories, frequency, recency, price ranges)
- Query `ConsumerBlock` / `ConsumerFavorite`: preference relationships
- Query `Offer` accept/pass/counter patterns per consumer
- Strip ALL PII before output: no names, emails, phones, addresses
- Output format: `{ "consumer_id_hash": str, "signal_categories": [...], "order_history_vector": [...], "preference_signals": {...} }`
- Use consistent hashing for consumer_id (SHA-256 of internal ID + salt) so vectors are non-invertible

**Acceptance Criteria:**
- [ ] Extractor produces records for all active consumers with ≥1 completed order
- [ ] No raw PII in output (names, emails, phones, addresses all absent)
- [ ] consumer_id_hash is non-invertible (cannot reconstruct original ID without the salt)
- [ ] Output validates against defined JSON schema
- [ ] Runs in < 10 minutes for 50,000 consumers
- [ ] Deleted/erased consumers (GDPR) produce NO output records

---

#### Task 1.1.2: Consumer Privacy Compliance Check

**Description:** Implement a validation layer that verifies no PII leaks into the extraction output before it proceeds to embedding.

**Subtasks:**
- Create `rag_service/validators/pii_validator.py`
- Regex-based PII detection: email patterns, phone patterns (E.164), Pakistani CNIC format
- NLP-based name detection (optional, for free-text fields)
- Run validator on every batch output before proceeding to embedding
- If PII detected: halt batch, log alert, quarantine the record

**Acceptance Criteria:**
- [ ] Validator catches emails, phone numbers, and CNIC numbers with >99% recall
- [ ] A batch with PII detected is halted and an alert is sent
- [ ] Clean batches proceed without delay (< 1 second overhead per 1000 records)
- [ ] Quarantined records are logged for manual review

---

### 1.2 Catalog & Product Data Extraction — MVP

#### Task 1.2.1: Catalog Listing Extractor

**Description:** Extract all active seller_listings with their attributes for vectorization.

**Subtasks:**
- Create `rag_service/extractors/catalog_extractor.py`
- Query `SellerListing` with status=active, is_deleted=False
- For retail/electronics: join to canonical product for SKU-level attributes
- For food/services: use brand-owned catalog item attributes
- Extract per listing: title, description, specs (JSON), price, ETA, mode, area/coverage, brand reliability tier, review rating + count
- Include stock status (only extract in-stock items for recommendation)
- Output format: `{ "listing_id": str, "text_content": str, "structured_attrs": {...}, "brand_reliability": float, "rating": float, "rating_count": int }`

**Acceptance Criteria:**
- [ ] Only active, in-stock listings are extracted
- [ ] Retail listings include canonical product metadata
- [ ] Food/service listings use brand-owned item data (no canonical SKU fabricated)
- [ ] text_content combines title + description + key specs into a single embedding-ready string
- [ ] Runs in < 5 minutes for 100,000 listings
- [ ] Deleted listings produce no output

---

#### Task 1.2.2: Review & Rating Aggregation Extractor

**Description:** Extract aggregated review/rating data per product/item for inclusion in catalog vectors.

**Subtasks:**
- Create `rag_service/extractors/review_extractor.py`
- Aggregate reviews by `review_target_type`:
  - `product` → group by canonical_product_id (retail/electronics)
  - `brand_item` → group by brand_catalog_item_id (food/services)
  - `seller` → group by brand_id
- Compute per target: avg_rating, rating_count, recent_sentiment (last 30 days)
- Extract top review keywords/themes (simple TF-IDF or keyword extraction)
- Output: `{ "target_id": str, "target_type": str, "avg_rating": float, "count": int, "sentiment": str, "keywords": [...] }`

**Acceptance Criteria:**
- [ ] Aggregation respects target-aware model (canonical product for retail, brand-owned for food)
- [ ] Only verified-buyer reviews included
- [ ] New items with no reviews output `{ "avg_rating": null, "count": 0 }`
- [ ] Sentiment analysis runs in < 2 minutes for 50,000 reviews

---

### 1.3 Brand & Reliability Data Extraction — MVP

#### Task 1.3.1: Brand Profile & Trust Data Extractor

**Description:** Extract brand profile data combined with platform-computed trust metrics for brand-level vectors.

**Subtasks:**
- Create `rag_service/extractors/brand_extractor.py`
- Query brand profiles: vertical, coverage areas, modes, hours, description
- Query reliability metrics: score, tier, components (on-time, as-described, offer-honor, inverse-dispute)
- Query badges: Best Value / Fastest / Most Reliable
- Query offer-honor rate + average time-to-offer (responsiveness)
- Output: `{ "brand_id": str, "vertical": str, "coverage_geojson": {...}, "reliability_score": float, "tier": str, "badges": [...], "text_profile": str }`

**Acceptance Criteria:**
- [ ] All verified, active brands extracted
- [ ] Reliability score is platform-computed (never brand-supplied)
- [ ] Unverified brands excluded from recommendation index
- [ ] Coverage stored as GeoJSON for spatial queries
- [ ] Runs in < 3 minutes for 5,000 brands

---

### 1.4 Market & Demand Data Extraction — MVP

#### Task 1.4.1: Aggregate Demand Signal Extractor

**Description:** Extract aggregated, anonymized demand patterns by category and area for market intelligence vectors.

**Subtasks:**
- Create `rag_service/extractors/demand_extractor.py`
- Aggregate signals by: category × area × time_bucket (daily/weekly)
- Compute: signal_count, avg_price_expectation, peak_hours, mode_distribution
- Identify unmet demand: signals with 0 offers or all offers expired
- Apply k-anonymity: suppress any cell with < 5 unique consumers
- Output: `{ "category": str, "area": str, "period": str, "signal_count": int, "unmet_count": int, "avg_price": float, "peak_hours": [...] }`

**Acceptance Criteria:**
- [ ] All data is aggregate (no individual consumer identifiable)
- [ ] Cells with < 5 unique consumers are suppressed
- [ ] Covers the last 90 days of signal history
- [ ] Unmet demand clearly flagged
- [ ] No raw consumer PII in output

---

## WP2: Data Embedding via Google Vertex AI Embedding Models

**Embedding Provider:** Google Vertex AI Embedding API (managed, no self-hosted models)
**Model:** `text-embedding-005` (or latest stable Vertex embedding model)
**Dimensions:** 768
**No local transformers or self-hosted models — all embedding generation goes through Vertex AI's managed API.**

---

### 2.1 Google Vertex AI Embedding Integration — MVP

#### Task 2.1.1: Vertex AI Embedding Service Setup

**Description:** Create the embedding service that calls Google Vertex AI's managed text embedding API — no local transformer models, no GPU/TPU workers needed.

**Subtasks:**
- Create `rag_service/embeddings/vertex_embedding_service.py`
- Integrate with **Google Vertex AI Text Embedding API** (model: `text-embedding-005` or `textembedding-gecko@003`)
- Authentication: GCP service account with `aiplatform.endpoints.predict` permission
- Configuration (from env vars):
  - `VERTEX_AI_PROJECT_ID`
  - `VERTEX_AI_REGION` (e.g., `us-central1`)
  - `VERTEX_AI_EMBEDDING_MODEL` (default: `text-embedding-005`)
- Create methods:
  - `generate_embedding(text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> List[float]`
  - `generate_embeddings_batch(texts: List[str], task_type: str = "RETRIEVAL_DOCUMENT") -> List[List[float]]`
  - `task_type` options: `RETRIEVAL_DOCUMENT` (for catalog/brand indexing), `RETRIEVAL_QUERY` (for signal/consumer queries)
- Handle Vertex AI rate limits (quota: ~600 requests/min for embedding):
  - Exponential backoff on 429 responses
  - Batch size capped at 250 texts per API call (Vertex limit)
  - Concurrent requests with rate limiter (max 5 parallel)
- Handle errors: timeout → retry (max 3); 5xx → retry; 4xx → log and skip record
- Output dimension: 768 floats per text (Vertex AI text-embedding-005 output)
- NO local GPU/TPU needed — all compute is on Google's managed infrastructure

**Acceptance Criteria:**
- [ ] Single text → 768-dim vector via Vertex AI API in < 500ms (p95)
- [ ] Batch of 250 texts → vectors in < 3 seconds (single API call)
- [ ] Rate limit handling: retries with exponential backoff, never crashes
- [ ] Empty/null text returns zero vector (not an error)
- [ ] Authentication via GCP service account (no hardcoded keys)
- [ ] `task_type` correctly set: RETRIEVAL_DOCUMENT for indexing, RETRIEVAL_QUERY for search queries
- [ ] No local transformers library, no PyTorch, no GPU allocation needed
- [ ] Vertex AI model version pinned in config (not auto-upgraded without testing)

---

#### Task 2.1.2: Catalog Text Vectorization via Vertex AI

**Description:** Convert catalog listing text content into embeddings using Google Vertex AI Embedding API.

**Subtasks:**
- Create `rag_service/embeddings/catalog_embedder.py`
- For each listing: combine `title + " " + description + " " + spec_keywords` into embedding input
- Call Vertex AI `generate_embeddings_batch()` with batches of 250 (Vertex batch limit)
  - `task_type = "RETRIEVAL_DOCUMENT"` (optimized for document indexing)
- Rate limit aware: process 100,000 listings across multiple batches with rate limiter
- Store result as: `{ "listing_id": str, "embedding": [float...768], "metadata": {...} }`
- Metadata includes: price, mode, area_id, brand_id, reliability_tier, rating (for Vertex AI restricts/filtering)
- Retry failed embeddings (network timeout, quota exhaustion) in a separate retry queue

**Acceptance Criteria:**
- [ ] Every active listing has a 768-dim embedding from Vertex AI
- [ ] Semantically similar items produce embeddings with cosine similarity > 0.7
- [ ] Batch processing handles 100,000 listings in < 30 minutes (rate-limit aware)
- [ ] Metadata attached for post-retrieval filtering
- [ ] Failed embeddings retried (not silently dropped)
- [ ] No local model inference (all calls go to Vertex AI API)

---

#### Task 2.1.3: Consumer Intent Vectorization via Vertex AI

**Description:** Convert consumer behavioral history into a preference embedding using Google Vertex AI Embedding API.

**Subtasks:**
- Create `rag_service/embeddings/consumer_embedder.py`
- For each consumer: aggregate their signal texts + order item descriptions into a "preference document"
- Weight recent activity higher (last 30 days = 2x weight vs 30-90 days)
- Call Vertex AI: `generate_embedding(preference_document, task_type="RETRIEVAL_DOCUMENT")`
- For new consumers (< 3 signals): use a default "cold-start" vector (pre-computed category average)
- For signal-time queries (real-time): `task_type="RETRIEVAL_QUERY"` for the consumer's active signal text

**Acceptance Criteria:**
- [ ] Consumer with pizza + coffee signal history has embedding close to food/beverage category
- [ ] Recency weighting means recent signals dominate the vector
- [ ] Cold-start consumers get a non-zero default vector (pre-computed, not a live API call)
- [ ] No PII in the preference document or embedding
- [ ] Real-time signal queries use RETRIEVAL_QUERY task_type (optimized for query matching)
- [ ] All embedding via Vertex AI managed API (no local model)

---

## WP3: Google Vertex AI Vector Store — Batch Indexing

---

### 3.1 Vector Store Infrastructure — MVP

#### Task 3.1.1: Create Vertex AI Matching Engine Index

**Description:** Provision the Vertex AI Matching Engine index infrastructure using Terraform/Pulumi.

**Subtasks:**
- Create Terraform module `infra/vertex_ai_index/`
- Define index with:
  - Algorithm: Tree-AH (Approximate Nearest Neighbor)
  - Dimensions: 768 (matching embedding model output)
  - Distance measure: Cosine similarity
  - Shard count: 2 (initial, scalable)
- Create index endpoint for online serving
- Configure VPC peering for private access from the Pulse API service
- Set up IAM: service account with `aiplatform.indexEndpoints.queryVectors` + `aiplatform.indexes.update`
- Output: index ID, endpoint ID, service account email

**Acceptance Criteria:**
- [ ] Index created successfully in the configured GCP project/region
- [ ] Endpoint accessible from the Pulse API service via private network
- [ ] Service account has minimum required permissions (no over-provisioning)
- [ ] Index accepts test vectors and returns nearest neighbors correctly
- [ ] Infrastructure is reproducible via Terraform plan/apply

---

#### Task 3.1.2: GCS Staging Bucket Setup

**Description:** Create a GCS bucket for staging batch data files before Vertex AI index updates.

**Subtasks:**
- Create GCS bucket: `pulse-rag-batch-staging-{env}`
- Configure lifecycle: delete objects older than 7 days (processed batches)
- Set IAM: service account can write; Vertex AI can read
- Enable versioning (for debugging failed batches)
- Configure CORS if needed for direct uploads

**Acceptance Criteria:**
- [ ] Bucket created with correct lifecycle policy
- [ ] Service account can upload files
- [ ] Vertex AI can read uploaded files for index updates
- [ ] Old batch files auto-deleted after 7 days

---

### 3.2 Batch Ingestion Pipeline — MVP

#### Task 3.2.1: Batch Data Preparation

**Description:** Create a service that formats embeddings + metadata into the JSONL format required by Vertex AI Matching Engine batch update.

**Subtasks:**
- Create `rag_service/batch/batch_formatter.py`
- Input: list of `{ "id": str, "embedding": [float...], "metadata": {...} }`
- Output: JSONL file where each line is `{"id": "...", "embedding": [...], "restricts": [...], "crowding_tag": "..."}`
- Map metadata to Vertex AI restricts (for filtered search):
  - `mode` → restrict namespace "mode" with allow-list tokens
  - `area_id` → restrict namespace "area"
  - `brand_id` → restrict namespace "brand" (for exclusion on blocked brands)
  - `in_stock` → restrict namespace "stock" (always "true" for indexed items)
- Implement crowding: `crowding_tag = brand_id` (limits results from single brand)
- Write to temp file, then upload to GCS staging bucket

**Acceptance Criteria:**
- [ ] Output JSONL validates against Vertex AI schema
- [ ] Each record has id, embedding (768 floats), restricts, and crowding_tag
- [ ] File size per batch ≤ 500MB (Vertex AI limit)
- [ ] Records with missing embeddings are skipped with a warning log
- [ ] Upload to GCS completes with verification (checksum)

---

#### Task 3.2.2: Vertex AI Index Batch Update Execution

**Description:** Create a Celery task that triggers a Vertex AI index update from staged batch files.

**Subtasks:**
- Create `rag_service/batch/index_updater.py`
- Celery task `update_vertex_index(index_id, gcs_uri)`:
  - Call Vertex AI `Index.update_embeddings()` or `IndexService.UpsertDatapoints()` batch API
  - For large updates: use the streaming update API with batch of datapoints
  - Monitor operation status (long-running operation pattern)
  - On success: log stats (records upserted, time taken)
  - On failure: log error, alert, keep previous index state
- Support both upsert (new/changed) and remove (deleted records) operations

**Acceptance Criteria:**
- [ ] Batch update of 10,000 vectors completes in < 10 minutes
- [ ] Upserted vectors are queryable within 5 minutes of completion
- [ ] Failed updates do not corrupt the existing index
- [ ] Removed IDs are no longer returned in queries
- [ ] Alert fires on failure (Slack/PagerDuty integration)

---

#### Task 3.2.3: Incremental Delta Batch (CDC)

**Description:** Implement change data capture to batch only new/modified/deleted records since the last successful run.

**Subtasks:**
- Create `rag_service/batch/delta_tracker.py`
- Track last successful batch timestamp per data type (Redis key: `rag:last_batch:{type}`)
- On each batch run:
  - Query records where `updated_at > last_batch_timestamp`
  - Query records where `is_deleted=True AND deleted_at > last_batch_timestamp` → generate remove operations
  - Process only the delta
- Update `last_batch_timestamp` on success
- Support forced full re-index (ignore timestamp, process all)

**Acceptance Criteria:**
- [ ] Delta batch processes only changed records (not full table scan each time)
- [ ] Deleted records generate remove operations in the batch
- [ ] Timestamp stored reliably (survives worker restarts)
- [ ] Full re-index mode processes everything regardless of timestamp
- [ ] A 1-hour delta batch for a catalog with 1000 changes completes in < 2 minutes

---

#### Task 3.2.4: Batch Orchestration Scheduler

**Description:** Configure scheduled batch runs at appropriate frequencies per data type.

**Subtasks:**
- Create Celery Beat schedule in `common/settings/celery_config.py`:
  - `catalog_batch`: every 1 hour
  - `brand_batch`: every 6 hours
  - `demand_batch`: daily at 02:00 UTC
  - `consumer_behavioral_batch`: daily at 03:00 UTC
- Each scheduled task:
  1. Run extractor
  2. Run PII validator
  3. Run transformer (generate embeddings)
  4. Run batch formatter
  5. Upload to GCS
  6. Trigger index update
  7. Update delta tracker timestamp
- Implement retry on failure (max 3 retries with exponential backoff)
- Dead-letter failed batches to a monitoring queue

**Acceptance Criteria:**
- [ ] Catalog updates reflect in recommendations within 2 hours of listing change
- [ ] All scheduled tasks fire on time (verified in monitoring)
- [ ] Failed tasks retry up to 3 times then alert
- [ ] Missed scheduled runs are detected and recovered on next cycle
- [ ] Each batch type has independent success/failure tracking

---

## WP4: Retrieval & Ranking Service

---

### 4.1 Consumer Recommendation Retrieval — MVP

#### Task 4.1.1: Recommendation Query Builder

**Description:** Build the service that constructs a Vertex AI vector query from a consumer's signal or preference context.

**Subtasks:**
- Create `rag_service/retrieval/query_builder.py`
- Input: signal text (for signal-based recs) OR consumer preference embedding (for personalized recs)
- Generate query embedding from input text using embedding service
- Build Vertex AI query with:
  - `deployed_index_id`: the catalog index endpoint
  - `queries`: the embedding vector
  - `neighbor_count`: 20 (retrieve top-20 candidates)
  - `restricts`: filter by mode (from signal), area (from signal location), exclude blocked brands
  - `per_crowding_attribute_neighbor_count`: 3 (max 3 results per brand)
- Return raw nearest-neighbor results

**Acceptance Criteria:**
- [ ] Query returns top-20 nearest catalog vectors within 200ms (p95)
- [ ] Blocked brands are excluded via restricts (never returned)
- [ ] Per-brand crowding limits results to 3 per brand (diversity)
- [ ] Mode filter ensures delivery signals only get delivery-capable results
- [ ] Area filter ensures only reachable listings are returned

---

#### Task 4.1.2: Post-Retrieval Re-Ranking

**Description:** Re-rank the raw vector retrieval results using the Pulse best-match formula (reliability → fit → price → speed).

**Subtasks:**
- Create `rag_service/retrieval/reranker.py`
- Input: top-20 raw results from vector search (with metadata)
- For each result, compute the Pulse best-match score:
  - `reliability_score`: from metadata.brand_reliability (same formula as offer ranking)
  - `fit_score`: cosine similarity from vector search (already computed by Vertex)
  - `price_score`: inverse normalized from metadata.price
  - `speed_score`: inverse normalized from metadata.eta
- Apply weighted formula: `reliability*0.40 + fit*0.30 + price*0.15 + speed*0.15`
- Sort by final score descending
- Return top-10 re-ranked results

**Acceptance Criteria:**
- [ ] Reliability leads the ranking (a highly reliable brand with slightly lower vector similarity ranks above a low-reliability exact match)
- [ ] RAG similarity feeds into the "fit" component only — never overrides reliability
- [ ] Re-ranking adds < 50ms latency
- [ ] Results are deterministic for the same inputs

---

#### Task 4.1.3: Recommendation API Endpoint

**Description:** Create the DRF API endpoint that serves recommendations to the consumer mobile app.

**Subtasks:**
- Create `GET /api/v1/recommendations/for-signal/{signal_id}/`
  - Auth required (consumer must own the signal)
  - Returns top-10 recommended catalog items (before offers arrive)
  - Includes: listing_id, title, price, ETA, brand_name, reliability_tier, rating, match_score
- Create `GET /api/v1/recommendations/personalized/`
  - Auth required
  - Returns top-10 based on consumer preference embedding (general discovery)
- Response format:
```json
{
  "recommendations": [
    { "listing_id": "...", "title": "...", "price": 1500, "eta_minutes": 30, "brand": "...", "reliability_tier": "highly_reliable", "rating": 4.5, "rating_count": 120, "match_score": 0.92 }
  ],
  "generated_at": "2025-01-01T12:00:00Z"
}
```
- Cache results in Redis (TTL: 5 minutes) to avoid redundant index queries
- Graceful degradation: if Vertex AI is unavailable, return empty list with `"fallback": true`

**Acceptance Criteria:**
- [ ] Endpoint returns within 300ms (p95) including cache miss
- [ ] Cache hit returns within 20ms
- [ ] Blocked brands never appear in results
- [ ] Anonymous consumers get generic area-based recommendations (no behavioral personalization)
- [ ] Vertex AI unavailable → returns empty list gracefully (no 500 error)
- [ ] Auth required; other consumer's signals return 403

---

### 4.2 Offer Ranking Enhancement — MVP

#### Task 4.2.1: RAG Integration into Offer Ranking Pipeline

**Description:** Enhance the existing offer relevance score computation with RAG-based semantic similarity as the "fit" component.

**Subtasks:**
- Modify `OfferRankingService.compute_fit_score()`:
  - Old: keyword/attribute matching between signal spec and offer listing
  - New: compute cosine similarity between signal embedding and listing embedding
  - Use cached embeddings (pre-computed during batch) — no real-time embedding generation needed
  - If embedding unavailable for a listing: fall back to attribute matching (graceful degradation)
- Normalize cosine similarity (0 to 1) into fit_score (0 to 100)
- Keep the overall formula unchanged: `reliability*0.40 + fit*0.30 + price*0.15 + speed*0.15`

**Acceptance Criteria:**
- [ ] Fit score now uses semantic similarity instead of keyword matching
- [ ] A "wireless bluetooth headphones" signal matches a "BT wireless earphones" listing with high fit
- [ ] If embeddings are unavailable, attribute matching is used (no failure)
- [ ] Reliability still leads — RAG only affects the 30% fit component
- [ ] Offer ranking latency increase < 10ms (embeddings are pre-cached)

---

## WP5: Ingestion Monitoring & Alerting

---

### 5.1 Pipeline Health Monitoring — MVP

#### Task 5.1.1: Batch Job Monitoring Dashboard

**Description:** Create monitoring for all RAG batch pipeline jobs with success/failure metrics and lag detection.

**Subtasks:**
- Create metrics in application monitoring (Prometheus/CloudMonitoring):
  - `rag_batch_runs_total{type, status}` — counter per batch type (success/failure)
  - `rag_batch_duration_seconds{type}` — histogram of batch duration
  - `rag_batch_records_processed{type}` — gauge of records in last batch
  - `rag_index_lag_seconds{type}` — time since last successful index update
  - `rag_vector_count{index}` — current vector count per index
- Create alert rules:
  - `rag_index_lag_seconds > 86400` (24h) → P1 alert
  - `rag_batch_runs_total{status="failure"}` increases → P2 alert
  - `rag_vector_count` drops by >10% in one batch → P1 alert (possible accidental mass deletion)
- Dashboard: Grafana/CloudMonitoring dashboard showing all metrics

**Acceptance Criteria:**
- [ ] All batch jobs emit metrics on completion (success or failure)
- [ ] Lag > 24h triggers P1 alert to Engineering On-Call
- [ ] >10% vector count drop triggers P1 alert (safety check before mass deletion)
- [ ] Dashboard shows: last run time, duration, records processed, current vector count per index
- [ ] Failed batch reason is logged and searchable

---

## WP6: Privacy & Compliance

---

### 6.1 GDPR/PDPA Consumer Deletion — MVP

#### Task 6.1.1: Consumer Vector Purge on Account Deletion

**Description:** When a consumer deletes their account (C-ACC-03), remove their behavioral vectors from the recommendation index.

**Subtasks:**
- Create `rag_service/privacy/consumer_purge.py`
- Listen to consumer deletion event (Django signal or Celery task chain)
- On deletion:
  - Look up consumer_id_hash in the consumer behavioral index
  - Issue a remove operation to Vertex AI for that vector ID
  - Log the purge in audit log
- Batch purge: if multiple deletions queue up, batch them (max latency: 24h)
- Integration with the existing GDPR erasure flow (CMP-04)

**Acceptance Criteria:**
- [ ] Deleted consumer's behavioral vector is removed within 24 hours
- [ ] After removal, no recommendations are generated FOR that consumer
- [ ] The consumer's history no longer influences OTHER consumers' recommendations
- [ ] Purge is audit-logged
- [ ] Purge works even if the consumer had no vector (no-op, not an error)

---

## WP7: API & Integration

---

### 7.1 Brand Intelligence API — FF

#### Task 7.1.1: Catalog Gap Detection Endpoint

**Description:** Create an API that tells a brand what categories/items have demand in their area that they don't currently serve.

**Subtasks:**
- Create `GET /api/v1/recommendations/brand-intel/gaps/?brand_id={id}`
- Auth: brand owner/admin JWT required
- Logic:
  - Get brand's current catalog categories and coverage area
  - Query demand index for the brand's area
  - Filter to categories NOT in the brand's current catalog
  - Rank by demand volume (highest unmet demand first)
  - Apply k-anonymity (suppress categories with < 5 signals)
- Response: `{ "gaps": [{ "category": "...", "demand_signals": 45, "avg_price_expectation": 1200 }] }`

**Acceptance Criteria:**
- [ ] Returns categories the brand doesn't serve but have demand in their area
- [ ] No individual consumer data exposed
- [ ] Categories with < 5 signals suppressed (k-anonymity)
- [ ] Only the brand's own area is shown (no cross-brand data)
- [ ] Auth required; other brand's intel returns 403

---

## WP8: Infrastructure & Deployment

---

### 8.1 GCP Resource Provisioning — MVP

#### Task 8.1.1: Terraform Configuration

**Description:** Write Terraform modules for all GCP resources needed by the RAG pipeline.

**Subtasks:**
- Create `infra/terraform/modules/rag/`:
  - `main.tf`: Vertex AI Index + Endpoint
  - `storage.tf`: GCS bucket for batch staging
  - `iam.tf`: Service accounts + IAM bindings
  - `variables.tf`: Configurable project, region, dimensions, shard count
  - `outputs.tf`: Index ID, endpoint ID, bucket name, SA email
- Environment-specific configurations (dev/staging/prod) via tfvars
- VPC peering configuration for private endpoint access

**Acceptance Criteria:**
- [ ] `terraform plan` shows expected resources with no errors
- [ ] `terraform apply` creates all resources successfully
- [ ] Index endpoint is reachable from the Pulse API service
- [ ] Service account has minimal required permissions
- [ ] Resources are tagged with environment and cost-center labels

---

### 8.2 Django Service Configuration — MVP

#### Task 8.2.1: RAG Service App Setup

**Description:** Create the Django app structure for the RAG recommendation service.

**Subtasks:**
- Create `rag_service/` Django app with:
  - `extractors/` — data extraction modules
  - `embeddings/` — Vertex AI embedding generation (NO local transformers)
  - `batch/` — batch formatting + index update
  - `retrieval/` — query building + re-ranking
  - `privacy/` — PII validation + consumer purge
  - `validators/` — output validation
  - `api/` — DRF views + serializers
  - `tasks.py` — Celery tasks
  - `urls.py` — URL routing
- Add to `INSTALLED_APPS`
- Configure settings:
  - `RAG_VERTEX_PROJECT_ID`
  - `RAG_VERTEX_REGION`
  - `RAG_CATALOG_INDEX_ID`
  - `RAG_CONSUMER_INDEX_ID`
  - `RAG_DEMAND_INDEX_ID`
  - `RAG_GCS_STAGING_BUCKET`
  - `RAG_EMBEDDING_MODEL`
  - `RAG_BATCH_SIZE` (default: 1000)

**Acceptance Criteria:**
- [ ] App structure created and importable
- [ ] Settings configured from environment variables
- [ ] Celery tasks discoverable by the worker
- [ ] URL routes registered and accessible
- [ ] App does not import or depend on consumer PII models directly (uses extractors only)

---

## Dependency Map

```
┌─────────────┐    ┌──────────────────────┐    ┌─────────────────┐    ┌───────────────┐
│ Extractors  │───▶│ Vertex AI Embedding  │───▶│ Batch Formatter │───▶│ GCS Staging   │
│ (DB queries)│    │ (managed API calls)  │    │ (JSONL + meta)  │    │ (Upload)      │
└─────────────┘    └──────────────────────┘    └─────────────────┘    └───────┬───────┘
                                                                               │
                                                                               ▼
┌─────────────┐    ┌──────────────┐    ┌─────────────────┐    ┌───────────────┐
│ Consumer App│◀───│ API Layer    │◀───│ Re-Ranker       │◀───│ Vertex AI     │
│ (Results)   │    │ (DRF views)  │    │ (Best-match)    │    │ Index Query   │
└─────────────┘    └──────────────┘    └─────────────────┘    └───────────────┘
```

## Key Technical Decisions

1. **Batch not streaming:** Index updates are periodic (1h–24h). Real-time indexing is V2.
2. **Vertex AI Matching Engine:** Chosen for managed scaling, GCP-native, and batch update support.
3. **Google Vertex AI Embedding Models ONLY:** All embedding generation via Vertex AI managed API (`text-embedding-005`). No local transformers library, no PyTorch, no self-hosted models, no GPU/TPU allocation needed for embedding. This keeps infrastructure simple and cost predictable.
4. **Pre-computed embeddings:** Catalog embeddings computed during batch via Vertex AI API and cached. Only the consumer's active signal text requires a real-time Vertex AI embedding call at query time.
5. **RAG enhances fit only:** The 30% "fit" component of best-match. Reliability (40%) always leads.
6. **Graceful degradation:** If Vertex AI is down, the platform works without RAG. Recommendations return empty; offer ranking falls back to attribute matching.
