CREATE TABLE reports (
    id TEXT PRIMARY KEY,
    report_type TEXT NOT NULL CHECK (report_type IN ('campaign_summary', 'engagement_scores')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    params TEXT NOT NULL DEFAULT '{}',
    file_path TEXT,
    error_message TEXT,
    created_by TEXT REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX idx_reports_status ON reports(status, created_at ASC);

CREATE TABLE worker_heartbeats (
    worker_id TEXT PRIMARY KEY,
    last_seen_at TEXT NOT NULL,
    pid INTEGER,
    meta TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_messages_variant_status ON messages(campaign_id, variant_id, status);
CREATE INDEX idx_messages_campaign_sent_at ON messages(campaign_id, sent_at, status);
