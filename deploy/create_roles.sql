-- Run once as a PostgreSQL superuser, after replacing the passwords:
--   psql -U postgres -f deploy/create_roles.sql
-- lims_owner runs migrations and platform commands. lims_app runs the web app.
-- Neither is a superuser and neither bypasses row-level security.
CREATE ROLE lims_owner LOGIN PASSWORD 'dev-only-password'
    NOSUPERUSER NOBYPASSRLS CREATEDB;   -- CREATEDB is for test runs; drop in production
CREATE ROLE lims_app LOGIN PASSWORD 'dev-only-password'
    NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE lims OWNER lims_owner;
-- Development and CI only: lets the test suite SET ROLE to the application role.
-- Do not run this line in production.
GRANT lims_app TO lims_owner;
