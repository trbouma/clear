"""PostgreSQL transaction boundaries for Clear's shared Store queries."""

import hashlib
import json
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

DDL = Path(__file__).with_name("postgres_0001.sql")
WRITER_LOCK = 0x434C454152
MUTABLE = {
    "mint_quotes",
    "cmus",
    "treasurers",
    "treasurer_grants",
    "service_commissioning",
    "commissioning_verifications",
}
APPEND = {
    "audit_log",
    "issue_batches",
    "signed_outputs",
    "spent_proofs",
    "treasury_nonces",
}


class StorageError(RuntimeError):
    """Driver diagnostics may contain credentials, proofs or signed outputs."""


def validate_url(url):
    try:
        options = conninfo_to_dict(url)
    except psycopg.Error:
        raise ValueError("invalid PostgreSQL URL") from None
    if (
        not url.startswith(("postgresql://", "postgres://"))
        or not all(options.get(k) for k in ("host", "dbname", "user"))
        or "service" in options
        or "options" in options
    ):
        raise ValueError("specify PostgreSQL host, database and user explicitly")
    return options


def _ledger_rows(cursor):
    # PostgreSQL returns NUMERIC for SUM(bigint). Clear amounts are integers.
    make_row = dict_row(cursor)

    def row(values):
        return make_row([int(v) if isinstance(v, Decimal) else v for v in values])

    return row


class Connection:
    """Only Store's fixed SQL uses qmark parameters. Values always bind separately."""

    def __init__(self, raw):
        self.raw = raw

    @staticmethod
    def _query(query):
        return query.replace("%", "%%").replace("?", "%s")

    def execute(self, query, values=()):
        return self.raw.execute(self._query(query), values)

    def executemany(self, query, values):
        with self.raw.cursor() as cursor:
            cursor.executemany(self._query(query), values)


@contextmanager
def session(url, *, write):
    validate_url(url)
    try:
        with psycopg.connect(url, connect_timeout=5, row_factory=_ledger_rows) as raw:
            raw.execute(
                "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE"
                if write
                else "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            raw.execute("SET LOCAL search_path = pg_catalog, clear_mint, pg_temp")
            raw.execute("SET LOCAL lock_timeout = '5s'")
            raw.execute("SET LOCAL statement_timeout = '30s'")
            if write:
                # Separate statement so the next read sees the previous writer.
                raw.execute("SELECT pg_advisory_xact_lock(%s)", (WRITER_LOCK,))
            yield Connection(raw)
    except psycopg.Error as exc:
        state = exc.sqlstate or "connection"
        raise StorageError(f"PostgreSQL operation failed ({state})") from None


def signature(raw):
    """Detect drift from the installed revision, including lost unique indexes."""
    digest = hashlib.sha256(DDL.read_bytes())
    for query in (
        """SELECT table_name, column_name, data_type, is_nullable, column_default,
                  identity_generation FROM information_schema.columns
           WHERE table_schema='clear_mint' ORDER BY table_name, ordinal_position""",
        """SELECT indexdef FROM pg_indexes WHERE schemaname='clear_mint'
           ORDER BY indexname""",
        """SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
           WHERE connamespace='clear_mint'::regnamespace ORDER BY conname""",
        """SELECT c.relname, c.relkind, c.relrowsecurity, i.indisvalid
           FROM pg_class c LEFT JOIN pg_index i ON i.indexrelid=c.oid
           WHERE c.relnamespace='clear_mint'::regnamespace ORDER BY c.relname""",
    ):
        digest.update(json.dumps(raw.execute(query).fetchall()).encode())
    return digest.hexdigest()


def check_revision(raw):
    metadata = raw.execute(
        "SELECT revision, signature FROM clear_mint.storage_revision"
    ).fetchall()
    if metadata != [{"revision": 1, "signature": signature(raw)}]:
        raise StorageError("PostgreSQL schema missing or incompatible")


def check_schema(raw):
    check_revision(raw)
    if raw.execute("""
        SELECT 1 FROM pg_roles WHERE rolname=current_user AND
        (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
         OR EXISTS (SELECT 1 FROM pg_namespace WHERE
                    has_schema_privilege(oid,'CREATE') AND nspname !~ '^pg_')
         OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid)
         OR has_database_privilege(current_database(),'CREATE'))
        """).fetchone():
        raise StorageError("unsafe PostgreSQL runtime role")
    rows = raw.execute("""
        SELECT c.relname, p.privilege FROM pg_class c
        CROSS JOIN unnest(ARRAY['INSERT','UPDATE','DELETE','TRUNCATE','SELECT',
                               'TRIGGER','REFERENCES']) AS p(privilege)
        WHERE c.relnamespace='clear_mint'::regnamespace AND c.relkind='r'
        AND has_table_privilege(c.oid,p.privilege)
        """)
    expected = {
        (name, "SELECT")
        for name in MUTABLE
        | APPEND
        | {"treasury_state", "mint_metadata", "storage_revision"}
    }
    expected.update((name, "INSERT") for name in MUTABLE | APPEND)
    expected.update((name, "UPDATE") for name in MUTABLE | {"treasury_state"})
    if {(r["relname"], r["privilege"]) for r in rows} != expected or raw.execute("""
        SELECT 1 FROM pg_class WHERE relnamespace='clear_mint'::regnamespace
        AND relkind='S' AND (NOT has_sequence_privilege(oid,'USAGE')
                             OR has_sequence_privilege(oid,'UPDATE'))
        """).fetchone():
        raise StorageError("incorrect PostgreSQL runtime grants")
