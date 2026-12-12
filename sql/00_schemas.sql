-- Rebuild from scratch: drop and recreate the three pipeline schemas.
DROP SCHEMA IF EXISTS analytics, core, staging CASCADE;
CREATE SCHEMA staging;
CREATE SCHEMA core;
CREATE SCHEMA analytics;
