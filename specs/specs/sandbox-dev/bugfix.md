# Bugfix: Web container boot loop — Vertex AI init blocks gunicorn workers

**Spec ID:** sandbox-dev
**Date:** 2026-09-16
**Status:** In Review

## Summary

`docker compose up` fails with `dependency web failed to start`. The `web`
container never becomes healthy (so `nginx`, which depends on it, never starts).
Root cause: `apps/ai_service/connection.py` initializes the Vertex AI embedding
model and vector store at **module import time**. When the GCP/Vertex settings
are populated (real-init path), that import performs blocking network I/O
(`vertexai_init`, `VertexAIEmbeddings(...)`, `VectorSearchVectorStoreDatastore.from_components(...)`).
Django imports the URLconf → `views.py` → `from apps.ai_service import connection`
during each gunicorn worker boot, so every worker hangs on the Vertex handshake
until gunicorn's `timeout = 120` fires, SIGKILLs the worker, and respawns it — a
permanent boot loop.

Log evidence (`docker compose logs web`):
```
connection.py:205 ... VertexAIEmbeddings(...)
[CRITICAL] WORKER TIMEOUT (pid:24)
[ERROR] Worker (pid:24) was sent SIGKILL! Perhaps out of memory?
```

## Affected Services

- `web` (gunicorn) — primary. Also unblocks `nginx` (depends_on web healthy).
- `apps/ai_service` — `connection.py`, and the decoupling test suite.

## Root Cause

Blocking external I/O executed at module import time, inside the gunicorn
worker-boot timeout window. It was previously masked because empty GCP settings
took the cheap `_DummyEmbedding`/`_DummyStore` fast path; populating the settings
switched execution to the real, blocking init path.

## Fix

Defer the real (blocking) Vertex init to **first access** via module-level
`__getattr__` (PEP 562), cached in a module global:

- Extract the real embedding/store construction into a `_build_connections()`
  function (the exact Branch A / Branch B logic that runs today, unchanged).
- Module import no longer calls `_build_connections()` on the real-init path.
  `connection.embedding_model` / `connection.vector_store` are produced lazily by
  `__getattr__` on first attribute access, then cached.
- `vector_store_available()` / `embedding_available()` access those attributes,
  so they still return a truthful answer (triggering the lazy build if needed).
- The `_SIMPLE_COMMANDS` fast path stays eager and quiet (cheap dummies), so
  `migrate`/`collectstatic`/`test` never build the real connections.
- A user-set/`mock.patch`-set module attribute always wins (PEP 562: `__getattr__`
  only fires when the attribute is not already present).

Net effect: worker boot performs zero Vertex network I/O; the handshake happens
on the first RAG request/task inside a normal request lifecycle.

## Acceptance Criteria

- [ ] `docker compose up` brings `web` to healthy; `nginx` starts.
- [ ] Importing `apps.ai_service.connection` performs no Vertex network I/O.
- [ ] `connection.embedding_model` / `connection.vector_store` still resolve to
      the real objects (or honest dummies) on first access.
- [ ] `vector_store_available()` / `embedding_available()` unchanged externally.
- [ ] Honest-failure contract preserved: failed branch yields `is_dummy=True`
      dummy with non-empty `unavailable_reason` and an ERROR log.
- [ ] `_SIMPLE_COMMANDS` (migrate/collectstatic/test/etc.) still get quiet dummies.
- [ ] `test_connection_decoupling.py` passes (updated to materialize via access).

## Scope

### In Scope
- `apps/ai_service/connection.py` lazy-init refactor.
- Minimal update to `apps/ai_service/tests/test_connection_decoupling.py` to
  trigger materialization at access time instead of import time.

### Out of Scope
- Changing gunicorn `timeout` / `preload_app` (band-aid, not the fix).
- Migrating off the deprecated `VertexAIEmbeddings` class (separate concern).
- Any change to `recommender.py`, `embedder.py`, `views.py` (callers already
  access lazily at call time).

## Dependencies

- Google Vertex AI SDK (`vertexai`, `langchain_google_vertexai`), GCS.

## References

- `#[[file:apps/ai_service/connection.py]]`
- `#[[file:apps/ai_service/tests/test_connection_decoupling.py]]`
- `#[[file:gunicorn.conf.py]]`
