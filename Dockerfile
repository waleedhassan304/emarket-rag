# Stage 1: Builder
FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# Stage 2: Production
FROM python:3.12-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/install/bin:$PATH" \
    PYTHONPATH="/install/lib/python3.12/site-packages"

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    postgresql-client \
    redis-tools \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 pulse \
    && useradd -u 1000 -g pulse -m -s /bin/bash pulse

COPY --from=builder /install /install
COPY . .
COPY docker/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.sh \
    && chown -R pulse:pulse /app

USER pulse

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
# ASGI app + uvicorn worker (Infiniti-style). UvicornWorker requires the ASGI
# entrypoint (pulse.asgi), not WSGI. Worker class + tuning come from
# gunicorn.conf.py (auto-loaded from the working dir).
CMD ["gunicorn", "pulse.asgi:application", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "4", "--timeout", "120"]
