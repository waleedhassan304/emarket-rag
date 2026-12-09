"""Gunicorn configuration for Pulse API."""
import multiprocessing
import os

# Server socket
bind = "0.0.0.0:8000"
backlog = 2048

# Workers
workers = int(os.getenv("GUNICORN_WORKERS", (2 * multiprocessing.cpu_count()) + 1))
worker_class = os.getenv("GUNICORN_WORKER_CLASS", "uvicorn.workers.UvicornWorker")
worker_connections = int(os.getenv("GUNICORN_WORKER_CONNECTIONS", "2000"))
threads = 1  # Not used with gevent

# Timeouts
timeout = 120
graceful_timeout = 30
keepalive = 5

# Limits
max_requests = 5000
max_requests_jitter = 500
limit_request_line = 8190
limit_request_fields = 100

# Logging
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s" %(D)s'

# Process naming
proc_name = "pulse"


# Server hooks
def pre_fork(server, worker):
    server.log.info("Worker spawning (pid: %s)", worker.pid)


def post_fork(server, worker):
    server.log.info("Worker spawned (pid: %s)", worker.pid)

    # Pre-warm the Vertex embedding model + vector store once per worker, in a
    # background thread, so the (slow) one-time cold-start handshake does not
    # block the first request past the proxy timeout (504). This worker class is
    # ``uvicorn.workers.UvicornWorker`` (asyncio) — matching Infiniti — so there
    # is no gevent monkey-patching and the Vertex/gRPC client works normally.
    # Best-effort: a failure just leaves the honest-dummy fallback + lazy retry.
    import threading

    def _warm():
        try:
            from apps.ai_service import connection
            connection.warmup()
            server.log.info("AI connection warmup complete (pid: %s)", worker.pid)
        except Exception as exc:
            server.log.warning("AI connection warmup failed (pid: %s): %s", worker.pid, exc)

    threading.Thread(target=_warm, name="ai-warmup", daemon=True).start()

def worker_exit(server, worker):
    server.log.info("Worker exited (pid: %s)", worker.pid)


def on_starting(server):
    server.log.info(
        "Pulse API starting — workers=%s, class=%s, connections=%s",
        workers,
        worker_class,
        worker_connections,
    )
