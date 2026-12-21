"""Optional receipt storage. No service imports in offline SQLite preflight."""

COLUMNS = """(
    lookup TEXT PRIMARY KEY NOT NULL,
    binding TEXT NOT NULL,
    sealed TEXT NOT NULL,
    expires BIGINT NOT NULL
)"""
SQLITE_TABLE = "CREATE TABLE IF NOT EXISTS refresh_receipts " + COLUMNS.replace(
    "BIGINT", "INTEGER"
)
SQLITE_INDEX = "CREATE INDEX IF NOT EXISTS refresh_expiry ON refresh_receipts(expires)"
