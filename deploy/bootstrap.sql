-- Administrator, once in an empty, dedicated project. Set login passwords privately.
BEGIN;
CREATE ROLE sentinel_migrate LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS CONNECTION LIMIT 1;
CREATE ROLE sentinel_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS CONNECTION LIMIT 2;
CREATE SCHEMA sentinel AUTHORIZATION sentinel_migrate;
REVOKE ALL ON SCHEMA sentinel FROM PUBLIC;
ALTER ROLE sentinel_migrate SET search_path = sentinel, pg_catalog;
ALTER ROLE sentinel_api SET search_path = sentinel, pg_catalog;
ALTER ROLE sentinel_api SET lock_timeout = '1s';
ALTER ROLE sentinel_api SET statement_timeout = '2s';
ALTER ROLE sentinel_api SET idle_in_transaction_session_timeout = '10s';
COMMIT;
