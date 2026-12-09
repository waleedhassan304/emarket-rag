# Pulse LMS API

A Django REST Framework application powering the Pulse Loyalty Management System. Built with Vertex AI, Vertex Vector Search (vector DB) RAG, GCS, PostgreSQL, Redis, Celery, and Nginx — fully containerized with Docker Compose.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Framework | Django 5.1+ / Django REST Framework |
| Database | PostgreSQL 16 + PgBouncer |
| Cache/Broker | Redis 7 |
| Async Tasks | Celery 5.4 + django-celery-beat |
| Server | Gunicorn + Nginx |
| Auth | JWT (djangorestframework-simplejwt) |
| API Docs | drf-spectacular (OpenAPI 3.0) |
| Testing | pytest + hypothesis (property-based) |
| Linting | ruff + black + isort |
| Containerization | Docker + Docker Compose |

## Quick Start

```bash
# 1. Clone and configure
git clone <repo-url>
cd pulse-api
cp .env.example .env

# 2. Build and start (8 services)
make docker-build
make docker-up

# 3. Initialize database
make migrate
make createsuperuser

# 4. Access the application
# API:       http://localhost/api/v1/
# Docs:      http://localhost/api/docs/
# Admin:     http://localhost/admin/
# Flower:    http://localhost:5555/
# Health:    http://localhost/health/
```

## Project Structure

```
pulse-api/
├── apps/                   # Django applications
│   ├── core/               # Health check, DLQ, shared utilities
│   ├── identity/           # User auth, registration, profiles
│   ├── rbac/               # Role-based access control
│   ├── catalog/            # Product/service catalog
│   ├── offer/              # Promotional offers
│   ├── transaction/        # Transaction history
│   ├── notification/       # Multi-channel notifications
│   ├── analytics/          # Reporting and metrics
│   ├── ai_service/         # AI-powered features
│   ├── gifting/            # Gift card management
│   ├── subscription/       # Subscription management
│   ├── tracking/           # Activity tracking
│   ├── scheduler/          # Job scheduling
│   ├── intent/             # User intent tracking
│   └── mobile/             # Mobile app config and version enforcement
├── pulse/                  # Django project config
│   ├── settings/           # Environment-specific settings
│   ├── urls.py             # Root URL configuration
│   ├── wsgi.py             # WSGI entrypoint
│   └── celery.py           # Celery app configuration
├── docker/                 # Docker configuration
│   ├── entrypoint.sh       # Container startup script
│   ├── nginx/              # Nginx reverse proxy config
│   ├── postgres/           # PostgreSQL custom config
│   ├── pgbouncer/          # Connection pooler config
│   └── redis/              # Redis config
├── docs/                   # Documentation
├── Dockerfile              # Multi-stage build
├── docker-compose.yml      # Service orchestration
├── docker-compose.override.yml  # Dev overrides
├── docker-compose.prod.yml      # Production overrides
├── Makefile                # Developer workflow commands
├── requirements.txt        # Python dependencies
└── .env.example            # Environment template
```

## Documentation

| Document | Description |
|----------|-------------|
| [Development Guide](docs/development.md) | Setup, commands, workflow, testing |
| [Docker Infrastructure](docs/docker.md) | Services, architecture, compose profiles, troubleshooting |
| [Database Architecture](docs/database.md) | PostgreSQL, PgBouncer, RLS, backups |
| [API Reference](docs/api.md) | Endpoints, authentication, rate limiting |
| [Mobile & Web API](docs/mobile-api.md) | Version enforcement, push notifications, platform-aware auth |
| [Celery Async Tasks](docs/celery.md) | Queues, DLQ, monitoring, task patterns |

## Services Architecture

```
┌─────────┐     ┌───────────┐     ┌──────────┐     ┌───────────┐
│  nginx  │────▶│    web    │────▶│ pgbouncer│────▶│ postgres  │
│   :80   │     │   :8000   │     │  :6432   │     │  :5432    │
└─────────┘     └───────────┘     └──────────┘     └───────────┘
                      │
                      ▼
                ┌──────────┐
                │  redis   │
                │  :6379   │
                └──────────┘
                      │
           ┌──────────┼──────────┐
           ▼          ▼          ▼
     ┌──────────┐ ┌────────┐ ┌────────┐
     │  worker  │ │  beat  │ │ flower │
     └──────────┘ └────────┘ │ :5555  │
                              └────────┘
```

## Common Tasks

```bash
make docker-up          # Start all services
make docker-down        # Stop all services
make docker-logs        # View logs
make docker-shell       # Shell into web container
make migrate            # Run migrations
make test               # Run tests
make lint               # Lint check
make format             # Auto-format code
```

## Environment

Copy `.env.example` to `.env` and configure:
- `SECRET_KEY` — Django secret (required, change in production)
- `DATABASE_URL` — PostgreSQL connection string
- `REDIS_URL` — Redis connection string
- `CELERY_BROKER_URL` — Celery message broker
- `NGINX_PORT` — Host port for web access (default: 80)

See `.env.example` for all available variables with defaults.

## License

Proprietary — Wertec / Pulse
