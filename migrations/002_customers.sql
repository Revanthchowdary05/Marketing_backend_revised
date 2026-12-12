-- Live emails stay unique. A soft-deleted row releases the address so it can be reused.
CREATE TABLE customers (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    phone TEXT,
    attributes TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE UNIQUE INDEX idx_customers_email_active
    ON customers(email) WHERE deleted_at IS NULL;

-- Keyset pagination for the default list (created_at, id), ignoring deleted rows.
CREATE INDEX idx_customers_created_id
    ON customers(created_at, id) WHERE deleted_at IS NULL;

CREATE INDEX idx_customers_email_sort
    ON customers(email, id) WHERE deleted_at IS NULL;

CREATE INDEX idx_customers_last_name_sort
    ON customers(last_name, id) WHERE deleted_at IS NULL;

CREATE TABLE tags (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE customer_tags (
    customer_id TEXT NOT NULL REFERENCES customers(id),
    tag_id TEXT NOT NULL REFERENCES tags(id),
    PRIMARY KEY (customer_id, tag_id)
);

CREATE INDEX idx_customer_tags_tag ON customer_tags(tag_id);

CREATE TABLE consents (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    channel TEXT NOT NULL CHECK (channel IN ('email', 'sms', 'push')),
    status TEXT NOT NULL CHECK (status IN ('opted_in', 'opted_out')),
    updated_at TEXT NOT NULL,
    UNIQUE (customer_id, channel)
);

CREATE INDEX idx_consents_customer ON consents(customer_id);
