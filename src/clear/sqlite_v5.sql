-- Frozen Clear v5 reference for offline validation only.
CREATE TABLE mint_quotes (
    id TEXT PRIMARY KEY,
    keyset_id TEXT NOT NULL,
    unit TEXT NOT NULL,
    amount_requested INTEGER NOT NULL,
    amount_paid INTEGER NOT NULL DEFAULT 0,
    amount_issued INTEGER NOT NULL DEFAULT 0,
    memo TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE issue_batches (
    request_hash TEXT PRIMARY KEY,
    quote_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    signatures TEXT NOT NULL
);

CREATE TABLE signed_outputs (
    b_ TEXT PRIMARY KEY,
    keyset_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    c_ TEXT NOT NULL,
    operation TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE spent_proofs (
    y TEXT PRIMARY KEY,
    keyset_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    reason TEXT NOT NULL,
    spent_at INTEGER NOT NULL
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    keyset_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    reference TEXT,
    created_at INTEGER NOT NULL
);

CREATE TABLE mint_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE treasurers (
    npub TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    added_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    removed_at INTEGER
);

CREATE TABLE treasurer_grants (
    id TEXT PRIMARY KEY,
    npub TEXT NOT NULL,
    scope TEXT NOT NULL,
    max_uses INTEGER NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    consumed_at INTEGER,
    keyset_id TEXT,
    FOREIGN KEY(npub) REFERENCES treasurers(npub)
);

CREATE TABLE cmus (
    keyset_id TEXT PRIMARY KEY,
    unit TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    public_listing INTEGER NOT NULL DEFAULT 1,
    friendly_name TEXT,
    friendly_unit_alias TEXT,
    treasurer_npub TEXT,
    material_kind TEXT NOT NULL,
    encrypted_secret TEXT,
    public_keys TEXT NOT NULL,
    max_order INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    activated_at INTEGER,
    description TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(treasurer_npub) REFERENCES treasurers(npub)
);

CREATE TABLE treasury_nonces (
    nonce TEXT PRIMARY KEY,
    pubkey TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE commissioning_verifications (
    id TEXT PRIMARY KEY,
    profile_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    configuration_fingerprint TEXT NOT NULL,
    software_version TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    keyset_id TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    completed_at INTEGER,
    issued INTEGER NOT NULL DEFAULT 0,
    retired INTEGER NOT NULL DEFAULT 0,
    evidence TEXT,
    failure_reason TEXT
);

CREATE TABLE treasury_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    verification_id TEXT,
    reason TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE service_commissioning (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL,
    operator_npub TEXT,
    request_event TEXT,
    attestation_event TEXT,
    descriptor_event TEXT,
    updated_at INTEGER NOT NULL
);

CREATE INDEX idx_audit_log_keyset_action
ON audit_log(keyset_id, action);

CREATE INDEX idx_signed_outputs_keyset_operation
ON signed_outputs(keyset_id, operation);

CREATE INDEX idx_spent_proofs_keyset_reason
ON spent_proofs(keyset_id, reason);

CREATE INDEX idx_mint_quotes_keyset
ON mint_quotes(keyset_id);

CREATE INDEX idx_treasurer_grants_npub_status
ON treasurer_grants(npub, status);

CREATE INDEX idx_treasurer_grants_status_created
ON treasurer_grants(status, created_at);

CREATE INDEX idx_treasurer_grants_npub_keyset
ON treasurer_grants(npub, keyset_id);

CREATE INDEX idx_cmus_treasurer_status
ON cmus(treasurer_npub, status);

CREATE INDEX idx_cmus_status_public_listing
ON cmus(status, public_listing);

CREATE INDEX idx_commissioning_verifications_status
ON commissioning_verifications(status);

CREATE INDEX idx_treasury_nonces_pubkey_action
ON treasury_nonces(pubkey, action);
