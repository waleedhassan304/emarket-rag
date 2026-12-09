FROM postgres:16-alpine

# Copy base PostgreSQL configuration
COPY docker/postgres/postgresql.conf /etc/postgresql/postgresql.conf

# Copy init scripts (executed alphabetically on first start)
COPY docker/postgres/init/ /docker-entrypoint-initdb.d/

# Ensure shell scripts are executable
RUN chmod +x /docker-entrypoint-initdb.d/*.sh 2>/dev/null || true

EXPOSE 5432

CMD ["postgres", "-c", "config_file=/etc/postgresql/postgresql.conf"]
