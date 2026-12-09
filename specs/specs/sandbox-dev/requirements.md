# Requirements: GCP Bucket & Vertex AI Connection

**Spec ID:** sandbox-dev
**Date:** 2026-08-30
**Status:** Draft

## Summary

Wire up Google Cloud Platform connectivity for the Pulse API, mirroring how the reference project (SANDBOX-INFINITI) does it. This adds a reusable connection layer for: (1) an Application Default Credentials (ADC) guard that normalizes `GOOGLE_APPLICATION_CREDENTIALS`, (2) Vertex AI initialization plus a Vertex AI Vector Search vector store and embedding model, and (3) a Google Cloud Storage (GCS) bucket client. Configuration (credential path, project, region, index/endpoint IDs, embedding model, bucket) is read from the environment. The connection layer degrades gracefully (honest-failure dummies) when config is missing or the SDK cannot reach Vertex, so the app still boots for local dev and management commands.

## Affected Apps

- `apps/ai_service` — hosts the new connection layer (`adc.py`, `connection.py`, GCS helper).
- `pulse/settings` — reads and exposes GCP/Vertex config from env; applies the ADC guard at settings import.
- Root config — `requirements.txt` (new GCP/Vertex/LangChain dependencies), `.env` and `.env.example` (new config keys).

## User Stories

- As a backend developer, I want a single, reusable Vertex AI + GCS connection module, so that RAG/AI features can retrieve embeddings and read/write bucket objects without re-initializing clients.
- As an operator, I want the credential path resolved safely (only exported when the key file exists), so that Workload Identity / ADC still works in deployed environments.
- As a developer running `migrate`/`test`/`runserver` locally, I want the app to boot even when Vertex config is absent, so that non-AI work is not blocked.

## Acceptance Criteria

- [ ] GCP/Vertex config keys are read from the environment via the existing `get_env` pattern in `pulse/settings/base.py`.
- [ ] `GOOGLE_APPLICATION_CREDENTIALS` is only exported when it names a readable file; otherwise it is removed so ADC falls back to the metadata server (ported ADC guard).
- [ ] A connection module in `apps/ai_service` initializes Vertex AI (`project`, `location`) and exposes an embedding model and a `VectorSearchVectorStoreDatastore` built from the index/endpoint IDs and staging bucket.
- [ ] A GCS client helper exposes a `storage.Client(project=...)` and bucket accessor for the configured bucket.
- [ ] When config is incomplete or Vertex init fails, the module assigns honest-failure dummies (logged at ERROR) and exposes an availability check — the app still imports and boots.
- [ ] Lightweight management commands (`migrate`, `makemigrations`, `collectstatic`, `check`, `shell`, `runserver`, `test`) skip real Vertex init quietly.
- [ ] The credential file `keys/demand-first-commerce-944d56268778.json` is referenced by path only; it is never committed and never printed.
- [ ] `python manage.py check` passes with the new module and settings.

## Scope

### In Scope

- ADC guard module in `apps/ai_service`.
- Vertex AI + Vector Search + embedding connection module in `apps/ai_service`.
- GCS bucket client helper in `apps/ai_service`.
- New env config keys in `.env` / `.env.example` and corresponding settings in `pulse/settings/base.py`.
- New Python dependencies in `requirements.txt`.

### Out of Scope

- Any RAG ingestion pipeline, retrieval endpoints, or embedding of Pulse data (no models, views, serializers, or Celery tasks that use the connection yet).
- Creating/provisioning the actual GCP index, endpoint, or bucket (assumed already created — values provided).
- Multi-tenant/org-scoping logic (no data queries introduced in this spec).

## Configuration Values (from user)

| Key | Value |
| --- | --- |
| Credential file | `keys/demand-first-commerce-944d56268778.json` |
| Project ID | `demand-first-commerce` |
| Region | `us-central1` |
| Index resource ID | `6880838324622196736` |
| Index Endpoint ID | `331584119634919424` |
| Deployed index ID | `demand_first_commerce_depl_1788077466968` |
| Embedding model | `text-embedding-005` |
| GCS bucket | `demand-first-commerce-rag` |

## Dependencies

- Google Cloud project `demand-first-commerce` with the Vertex AI index/endpoint and bucket already provisioned.
- New pip packages: `google-cloud-aiplatform`, `langchain-google-vertexai`, `google-cloud-storage` (and `google-cloud-datastore` for the datastore-backed vector store, matching the reference).
- Service account key present at `keys/demand-first-commerce-944d56268778.json` (mounted at `/app/keys/...` in Docker).

## References

- Reference ADC guard: SANDBOX-INFINITI/core/adc.py
- Reference connection module: SANDBOX-INFINITI/baserag/connection.py
- Target settings: #[[file:pulse/settings/base.py]]
