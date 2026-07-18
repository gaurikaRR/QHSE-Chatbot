-- Run this once against your local PostgreSQL database to set up the schema.
-- Prerequisites: PostgreSQL 13+ with the pgvector extension installed.
-- NOTE: the table name and VECTOR(768) dimension below must match
-- table_name / embedding_dimensions in config.yaml. If you change either
-- value in config.yaml, update this file (and re-run it) to match.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS document_chunks (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT      NOT NULL,
    content      TEXT      NOT NULL,
    embedding    VECTOR(768),
    access_level TEXT      NOT NULL DEFAULT 'public',
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

-- IVFFlat index for fast approximate nearest-neighbour search.
-- Rebuild after bulk inserts with: REINDEX INDEX document_chunks_embedding_idx;
CREATE INDEX IF NOT EXISTS document_chunks_embedding_idx
    ON document_chunks
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

CREATE INDEX IF NOT EXISTS document_chunks_access_level_idx
    ON document_chunks (access_level);

-- ---------- Role-Based Access Control (Adempiere-style schema) ----------
-- Modeled on Adempiere's AD_Role / AD_User / AD_User_Roles / AD_*_Access
-- pattern: roles and permissions are data in the database, not a config
-- file, so they can be managed (added/edited) via SQL or pgAdmin without
-- touching code or redeploying.

CREATE TABLE IF NOT EXISTS ad_role (
    ad_role_id  BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE,
    created     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Login is by email (see auth.py); username is kept as an internal handle.
CREATE TABLE IF NOT EXISTS ad_user (
    ad_user_id    BIGSERIAL PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Many-to-many: a user can hold more than one role (as in Adempiere).
CREATE TABLE IF NOT EXISTS ad_user_roles (
    ad_user_id BIGINT  NOT NULL REFERENCES ad_user(ad_user_id) ON DELETE CASCADE,
    ad_role_id BIGINT  NOT NULL REFERENCES ad_role(ad_role_id) ON DELETE CASCADE,
    is_active  BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (ad_user_id, ad_role_id)
);

-- Adempiere's analog of AD_Table_Access / AD_Record_Access, scoped to this
-- project's document access-tier model: which access_level tiers (see
-- document_chunks.access_level) a role is permitted to retrieve.
CREATE TABLE IF NOT EXISTS ad_role_access_level (
    ad_role_id   BIGINT  NOT NULL REFERENCES ad_role(ad_role_id) ON DELETE CASCADE,
    access_level TEXT    NOT NULL,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (ad_role_id, access_level)
);

-- ---------- UI Feature Access Control (Adempiere AD_Window / AD_Field style) ----------
-- Each named UI feature (panel, button, section) is a row in ad_ui_feature.
-- ad_role_ui_access controls which roles see which features.
-- The /login endpoint returns the permitted feature list for the authenticated
-- role; the frontend renders only those features — the HTML for hidden features
-- is never shown, not just CSS-hidden.

CREATE TABLE IF NOT EXISTS ad_ui_feature (
    feature_id   BIGSERIAL PRIMARY KEY,
    feature_key  TEXT    NOT NULL UNIQUE,   -- identifier used in frontend JS
    description  TEXT,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS ad_role_ui_access (
    ad_role_id   BIGINT  NOT NULL REFERENCES ad_role(ad_role_id) ON DELETE CASCADE,
    feature_id   BIGINT  NOT NULL REFERENCES ad_ui_feature(feature_id) ON DELETE CASCADE,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY  (ad_role_id, feature_id)
);

-- Seed the feature catalogue (idempotent)
INSERT INTO ad_ui_feature (feature_key, description) VALUES
    ('upload_panel',       'Admin document upload panel and trigger button'),
    ('source_citations',   'Source document chips shown below bot answers'),
    ('suggested_questions','Starter question suggestion chips on empty chat')
ON CONFLICT (feature_key) DO NOTHING;
