# Development Guide

## Prerequisites

- Docker Desktop (v24+)
- Docker Compose (v2+)
- Git

## Quick Start

```bash
# Clone the repository
git clone <repo-url>
cd pulse-api

# Copy environment file
cp .env.example .env

# Build and start all services
make docker-build
make docker-up

# Run database migrations
make migrate

# Create admin user
make createsuperuser
```

The application will be available at:
- **API**: http://localhost/api/v1/
- **Admin**: http://localhost/admin/
- **API Docs**: http://localhost/api/docs/
- **Flower**: http://localhost:5555/

## Makefile Commands

### Docker Lifecycle

| Command | Description |
|---------|-------------|
| `make docker-build` | Build all Docker images |
| `make docker-up` | Start all services in background |
| `make docker-down` | Stop all services |
| `make docker-restart` | Restart all services |
| `make docker-logs` | Follow logs from all services |
| `make docker-shell` | Open bash shell in web container |

### Django Commands (Docker-wrapped)

| Command | Description |
|---------|-------------|
| `make migrate` | Apply database migrations |
| `make makemigrations` | Generate new migrations |
| `make createsuperuser` | Create Django admin user |
| `make shell` | Open Django shell_plus |
| `make test` | Run pytest suite |
| `make lint` | Run ruff linter |

### Local Development (without Docker)

| Command | Description |
|---------|-------------|
| `make run` | Start Django dev server |
| `make celery` | Start Celery worker |
| `make beat` | Start Celery beat scheduler |
| `make format` | Auto-format code (ruff + black + isort) |

### Production

| Command | Description |
|---------|-------------|
| `make docker-prod-build` | Build production images |
| `make docker-prod-up` | Start in production mode |

## Environment Variables

All environment variables are documented in `.env.example`. Key variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `SECRET_KEY` | — | Django secret key (required) |
| `DJANGO_SETTINGS_MODULE` | `pulse.settings.development` | Settings module |
| `DATABASE_URL` | `postgres://pulse:pulse@pgbouncer:6432/pulse` | Database connection |
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection |
| `CELERY_BROKER_URL` | `redis://redis:6379/0` | Celery broker |
| `GUNICORN_WORKERS` | 4 | Gunicorn worker count |
| `NGINX_PORT` | 80 | Host port for Nginx |

## Live Code Reload

In development mode (default), the `docker-compose.override.yml` mounts the project directory into the container. Gunicorn runs with `--reload` so code changes are picked up automatically without rebuilding.

## Debug Toolbar

Django Debug Toolbar is available in development mode at `/__debug__/`. It auto-detects the Docker gateway IP for `INTERNAL_IPS`.

## Running Tests

```bash
# Run all tests
make test

# Run with coverage
docker compose exec web pytest --cov=apps --cov-report=html

# Run specific app tests
docker compose exec web pytest apps/core/
```

## Code Quality

```bash
# Lint check
make lint

# Auto-format
make format
```

Tools: ruff (linting), black (formatting), isort (import sorting)

## Adding a New App

1. Create the app directory under `apps/`:
   ```bash
   docker compose exec web python manage.py startapp <app_name> apps/<app_name>
   ```
2. Add `"apps.<app_name>"` to `INSTALLED_APPS` in `pulse/settings/base.py`
3. Create URL patterns in `apps/<app_name>/urls.py`
4. Register URLs in `pulse/urls.py`
5. Run `make makemigrations` if models are added
