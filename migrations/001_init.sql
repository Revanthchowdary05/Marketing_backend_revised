-- Baseline marker. The runner creates schema_migrations itself.
CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT INTO app_meta (key, value) VALUES ('app', 'marketing-ops');
