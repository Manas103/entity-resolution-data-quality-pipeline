-- Target PostgreSQL schema for the resolved-entity store and the
-- schema-drift quarantine table.
--
-- PostgreSQL is not installed as a service on the build machine (see
-- README "building and running"), so this file documents the schema the
-- pipeline is designed against rather than being exercised by CI. The
-- DuckDB-backed batch matching workload in erdq/blocking.py and the
-- scripts under scripts/ are what is actually run and measured; this
-- schema is what a production deployment would load erdq's output into.
--
-- Stand-up (documented, not run in this repo):
--   docker run --name erdq-pg -e POSTGRES_PASSWORD=erdq -p 5432:5432 -d postgres:16
--   psql -h localhost -U postgres -f sql/schema.sql

CREATE TABLE IF NOT EXISTS resolved_entities (
    entity_cluster_id  TEXT PRIMARY KEY,
    canonical_name     TEXT NOT NULL,
    state               CHAR(2) NOT NULL,
    zip5                CHAR(5),
    storage_capacity_sqft NUMERIC(12, 1),
    max_payload_lbs        NUMERIC(14, 1),
    member_record_count INTEGER NOT NULL,
    resolved_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS resolved_entity_members (
    record_id           TEXT PRIMARY KEY,
    entity_cluster_id   TEXT NOT NULL REFERENCES resolved_entities(entity_cluster_id),
    source_system       TEXT NOT NULL CHECK (source_system IN ('wms', 'erp', 'utility', 'insurance')),
    match_score          NUMERIC(5, 2)
);

-- Every batch that arrives is checked against the schema contract in
-- erdq/schema_contract.py before any of its rows may reach
-- resolved_entity_members. A batch that fails the check is quarantined
-- here in full, never partially, and never silently dropped; see
-- erdq.drift.route_batches for the invariant this table exists to
-- support.
CREATE TABLE IF NOT EXISTS quarantined_batches (
    batch_id             BIGSERIAL PRIMARY KEY,
    source_system        TEXT NOT NULL,
    row_count             INTEGER NOT NULL,
    violation_categories  TEXT[] NOT NULL,
    violation_detail      JSONB NOT NULL,
    quarantined_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    released_at           TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_quarantined_batches_source
    ON quarantined_batches (source_system, quarantined_at);

CREATE INDEX IF NOT EXISTS idx_resolved_members_cluster
    ON resolved_entity_members (entity_cluster_id);
