-- database incident, owned by role incident (the copilot creates its tables on start). Idempotent.
-- psql -v pw=...   (as the postgres superuser)
SELECT 'CREATE ROLE incident LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'incident') \gexec
ALTER ROLE incident PASSWORD :'pw';
SELECT 'CREATE DATABASE incident OWNER incident' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'incident') \gexec
