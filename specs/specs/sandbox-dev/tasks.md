# Tasks: GCP Bucket & Vertex AI Connection

**Spec ID:** sandbox-dev
**Date:** 2026-08-30
**Status:** Not Started

## Pre-Implementation

- [x] Requirements reviewed and approved
- [x] Design reviewed and approved
- [x] Confirm vector store type: Datastore-backed (`VectorSearchVectorStoreDatastore`) vs plain (`VectorSearchVectorStore`)
- [x] Dependencies identified and available

## Dependency Tasks

- [x] Add `google-cloud-aiplatform`, `langchain-google-vertexai`, `google-cloud-storage`, `google-cloud-datastore` to `requirements.txt` (pinned versions)
- [x] Install dependencies into the environment (`pip install -r requirements.txt`)

## Config Tasks

- [x] Append GCP/Vertex config block to `.env.example` (placeholders)
- [x] Append GCP/Vertex config block to `.env` (real values: project `demand-first-commerce`, region `us-central1`, index `6880838324622196736`, endpoint `331584119634919424`, deployed index `demand_first_commerce_depl_1788077466968`, embedding `text-embedding-005`, bucket `demand-first-commerce-rag`)
- [x] Add GCP settings constants + `apply_adc_guard()` call to `pulse/settings/base.py`

## Connection Layer Tasks

- [x] Create `apps/ai_service/adc.py` (ported ADC guard: `apply_adc_guard`, `_is_usable_key_file`)
- [x] Create `apps/ai_service/connection.py` (Vertex init, embedding model, `VectorSearchVectorStoreDatastore`, dummies, `vector_store_available()`, `search_ids_by_prefix`, `get_storage_client()`, `get_bucket()`)

## Verification

- [x] No diagnostics errors on new/modified files
- [x] `python manage.py check` passes
- [x] Import smoke test: `from apps.ai_service.connection import vector_store_available, get_bucket` succeeds
- [x] Management command path assigns dummies quietly (no ERROR spam on `migrate`/`check`)
- [x] ADC guard behavior verified (readable key path exported; missing path popped from env)
- [x] Credential file `keys/demand-first-commerce-944d56268778.json` referenced by path only — not committed, not printed
- [x] `.env` is NOT staged/committed