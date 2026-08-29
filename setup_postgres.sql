-- ===========================================================================
--  AURA / Techspire College  —  PostgreSQL setup
--  One-time database + role creation for the SQLite -> PostgreSQL migration.
--
--  RUN THIS ONCE, as the postgres superuser, from the repo root:
--      psql -U postgres -f setup_postgres.sql
--
--  IMPORTANT:
--    * Change 'change-me' below to a REAL password.
--    * Use letters + digits only (no spaces, quotes, or symbols like & % ! ^ |)
--      so it round-trips cleanly through the migration script and .env file.
--    * Use the SAME password when migrate_to_postgres.bat asks for it.
-- ===========================================================================

CREATE DATABASE aura;

CREATE USER aura_user WITH PASSWORD '123456';

ALTER ROLE aura_user SET client_encoding TO 'utf8';
ALTER ROLE aura_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE aura_user SET timezone TO 'Asia/Kathmandu';

GRANT ALL PRIVILEGES ON DATABASE aura TO aura_user;
ALTER ROLE aura_user CREATEDB;            -- lets `manage.py test` build test_aura
ALTER DATABASE aura OWNER TO aura_user;   -- makes the schema grant below reliable

-- Postgres 15/16 lock down the public schema; grant it explicitly so `migrate`
-- can create tables (otherwise: "permission denied for schema public").
\connect aura
GRANT ALL ON SCHEMA public TO aura_user;

-- Note: if you re-run this after a failed attempt and it says
--   "database \"aura\" already exists", either skip this file or first run:
--   DROP DATABASE aura;   (safe here — the real data still lives in db.sqlite3)
