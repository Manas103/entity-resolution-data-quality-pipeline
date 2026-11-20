-- Documented production target. The benchmark and tests exercise the
-- equivalent logic against the in-memory MilestoneStore (src/store.ts);
-- no PostgreSQL service is installed on the build machine (see BUILDER
-- playbook section 3), the same documented-not-exercised-live precedent
-- used for Kafka in model-validation-alerting.

CREATE TABLE IF NOT EXISTS milestone_source_record (
    source        TEXT NOT NULL,
    source_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    due_date      DATE NOT NULL,
    container     TEXT NOT NULL,
    updated_at_ms BIGINT NOT NULL,
    PRIMARY KEY (source, source_id)
);

CREATE TABLE IF NOT EXISTS milestone_canonical (
    canonical_id     TEXT PRIMARY KEY,
    title            TEXT NOT NULL,
    agreed_due_date  DATE, -- NULL when the group has an open conflict
    member_count     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS milestone_canonical_member (
    canonical_id  TEXT NOT NULL REFERENCES milestone_canonical(canonical_id),
    source        TEXT NOT NULL,
    source_id     TEXT NOT NULL,
    PRIMARY KEY (canonical_id, source, source_id),
    FOREIGN KEY (source, source_id) REFERENCES milestone_source_record(source, source_id)
);

CREATE TABLE IF NOT EXISTS milestone_conflict (
    canonical_id  TEXT PRIMARY KEY REFERENCES milestone_canonical(canonical_id),
    status        TEXT NOT NULL DEFAULT 'needs_review',
    opened_at_ms  BIGINT NOT NULL
);

-- Idempotent upsert: a full re-sync against identical source data touches
-- 0 rows because the WHERE clause excludes no-op writes.
-- INSERT INTO milestone_source_record (source, source_id, title, due_date, container, updated_at_ms)
-- VALUES ($1, $2, $3, $4, $5, $6)
-- ON CONFLICT (source, source_id) DO UPDATE
--   SET title = EXCLUDED.title, due_date = EXCLUDED.due_date,
--       container = EXCLUDED.container, updated_at_ms = EXCLUDED.updated_at_ms
--   WHERE milestone_source_record.title IS DISTINCT FROM EXCLUDED.title
--      OR milestone_source_record.due_date IS DISTINCT FROM EXCLUDED.due_date
--      OR milestone_source_record.container IS DISTINCT FROM EXCLUDED.container
--      OR milestone_source_record.updated_at_ms IS DISTINCT FROM EXCLUDED.updated_at_ms;
