-- Create pulse database user and grant privileges
-- Note: The POSTGRES_USER and POSTGRES_DB env vars handle the default db/user creation.
-- This script ensures the pulse user has full privileges on the pulse database.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'pulse') THEN
        CREATE ROLE pulse WITH LOGIN PASSWORD 'pulse';
    END IF;
END
$$;

GRANT ALL PRIVILEGES ON DATABASE pulse TO pulse;
ALTER DATABASE pulse OWNER TO pulse;

-- Grant access to pg_shadow for PgBouncer auth_query
GRANT pg_read_all_stats TO pulse;
CREATE OR REPLACE FUNCTION public.lookup_user(uname TEXT) RETURNS TABLE(usename name, passwd text) AS $$
    SELECT usename, passwd FROM pg_shadow WHERE usename = uname;
$$ LANGUAGE sql SECURITY DEFINER;
