"""Optional transfer quotes. Separate from issuance and refresh receipts."""

COLUMNS = """(
    quote TEXT PRIMARY KEY NOT NULL,
    retry TEXT NOT NULL UNIQUE,
    verifier TEXT NOT NULL,
    mint TEXT NOT NULL,
    unit TEXT NOT NULL,
    keyset_id TEXT NOT NULL,
    amount BIGINT NOT NULL CHECK (amount > 0),
    receiver TEXT NOT NULL,
    relay TEXT NOT NULL,
    created BIGINT NOT NULL,
    expires BIGINT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('UNPAID','DETECTED','PAID','CLAIMED')),
    event TEXT UNIQUE,
    sealed TEXT,
    CHECK ((state='UNPAID' AND event IS NULL AND sealed IS NULL)
        OR (state<>'UNPAID' AND event IS NOT NULL AND sealed IS NOT NULL))
)"""
SQLITE_TABLE = "CREATE TABLE IF NOT EXISTS payment_requests " + COLUMNS.replace(
    "BIGINT", "INTEGER"
)
SQLITE_INDEX = (
    "CREATE INDEX IF NOT EXISTS payment_expiry ON payment_requests(state,expires)"
)
