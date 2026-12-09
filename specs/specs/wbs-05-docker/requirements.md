# Requirements: Docker & Docker Compose Infrastructure

**Spec ID:** wbs-05-docker
**Date:** 2026-06-30
**Status:** Draft

## Summary

Complete Docker infrastructure for the Pulse LMS Django application. This includes a multi-stage Dockerfile, full Docker Compose orchestration of all services (PostgreSQL, PgBouncer, Redis, Django/Gunicorn, Celery Worker, Celery Beat, Flower, Nginx), environment management, health checks, and developer workflow commands via Makefile.

## Affected Services

- pulse-api (the monolithic Django application)

## Current State

The following already exists:
- `docker-compose.yml` — partial (postgres, pgbouncer, redis, celery-worker, celery-beat, flower). Missing: web (Django/Gunicorn), nginx services.
- `docker/postgres/` — Dockerfile, postgresql.conf, init scripts, backup/restore scripts
- `docker/pgbouncer/` — pgbouncer.ini, entrypoint.sh
- `docker/redis/` — redis.conf
- `.env.example` — basic env vars
- `Makefile` — basic targets (docker-up, docker-down, run, test, lint, migrate, etc.)

**Missing (to be created per WBS-05):**
- `Dockerfile` (multi-stage build)
- `.dockerignore`
- `docker/entrypoint.sh` (wait for DB/Redis, run migrations, collectstatic)
- `docker/nginx/nginx.conf` (main Nginx config)
- `docker/nginx/conf.d/pulse.conf` (server block with proxy, rate limiting, static serving)
- `docker/nginx/conf.d/proxy_params.conf` (shared proxy headers)
- `docker-compose.override.yml` (dev overrides)
- `docker-compose.prod.yml` (production overrides)

**To be updated:**
- `docker-compose.yml` — add `web` and `nginx` services, add networks, update volume declarations
- `.env.example` — add missing vars (ports, gunicorn, stripe placeholders, etc.)
- `Makefile` — add Docker-wrapped Django commands and additional Docker targets

## User Stories

- As a developer, I want to run `docker compose up` and have the entire stack (DB, cache, web, workers, proxy) start with proper health checks and dependency ordering, so that I can develop locally without manual service setup.
- As a developer, I want a multi-stage Dockerfile that produces a lean production image (<500MB), so that deployments are fast and secure.
- As a developer, I want an entrypoint script that waits for dependencies (DB, Redis) before starting the app, so that services don't crash on startup race conditions.
- As a developer, I want Nginx to serve static/media files directly and proxy API requests to Django with rate limiting and security headers, so that the stack mirrors production.
- As a developer, I want separate compose override files for dev and prod, so that I can switch between environments cleanly.
- As a developer, I want `make` targets for common Docker operations (build, up, down, logs, shell, migrate, test), so that I don't have to remember long docker compose commands.

## Acceptance Criteria

- [ ] `Dockerfile` builds successfully using multi-stage (builder → production)
- [ ] Image runs as non-root user `pulse` (UID 1000)
- [ ] `.dockerignore` excludes `.git`, `__pycache__`, `.env*`, `node_modules`, `docker/`, `.agents/`, `.kiro/`, `*.md`, `backups/`, `.vscode/`
- [ ] `docker/entrypoint.sh` waits for PostgreSQL and Redis before proceeding
- [ ] Entrypoint runs migrations only when CMD is `gunicorn` (not for celery workers)
- [ ] `docker compose up` starts all 8 services with correct dependency ordering
- [ ] All services pass their health checks within 60 seconds of startup
- [ ] Nginx serves `/static/` and `/media/` directly (no proxy to Django)
- [ ] Nginx proxies `/api/`, `/admin/`, `/api/docs/` to Django
- [ ] Rate limiting is applied: 30r/s for API, 10r/m for auth endpoints
- [ ] Security headers present on all Nginx responses (X-Content-Type-Options, X-Frame-Options, X-XSS-Protection, Referrer-Policy)
- [ ] `docker-compose.override.yml` enables volume mounts for live code reload in dev
- [ ] `docker-compose.prod.yml` disables volume mounts, adds resource limits, sets restart policies
- [ ] `.env.example` documents all environment variables with safe defaults
- [ ] Makefile has targets: `docker-up`, `docker-down`, `docker-build`, `docker-logs`, `docker-shell`, `docker-restart`, `migrate`, `makemigrations`, `createsuperuser`, `shell`, `test`, `lint`
- [ ] Data persists across `docker compose down && docker compose up` (volumes for postgres, redis, static, media)

## Scope

### In Scope

- Multi-stage Dockerfile (builder + production)
- `.dockerignore`
- `docker/entrypoint.sh` with DB/Redis wait loops
- Nginx config (main + server block + proxy params)
- Docker Compose: add `web` and `nginx` services to existing `docker-compose.yml`
- `docker-compose.override.yml` (dev)
- `docker-compose.prod.yml` (production)
- Update `.env.example` with all required vars
- Expand `Makefile` with Docker-wrapped commands
- Custom PostgreSQL Dockerfile (already exists, verify/update)

### Out of Scope

- CI/CD pipeline configuration
- Cloud deployment (GCP, AWS, etc.)
- SSL/TLS certificate management (handled at load balancer level in production)
- Container registry setup
- Kubernetes manifests
- Monitoring/alerting (beyond Flower for Celery)

## Dependencies

- Existing `docker/postgres/`, `docker/pgbouncer/`, `docker/redis/` configurations
- Existing `pulse/` Django project structure (wsgi.py, settings, manage.py)
- `requirements/prod.txt` (for pip install in Dockerfile)
- Django health check endpoint at `/health/` (must exist or be created)

## References

- WBS document: `wbs/wbs-05-docker.md`
- Existing docker-compose: `docker-compose.yml`
- Existing docker configs: `docker/`
