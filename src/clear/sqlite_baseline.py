"""Offline preflight for a standalone Clear v5 SQLite backup.

Deliberately independent of Settings, Store, keys and application startup.
"""

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

VERSION = 5


class BaselineError(ValueError):
    """Fixed diagnostic messages suitable for operator output."""


def _schema(db):
    objects = {}
    for kind, name, sql in db.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
    ):
        if kind not in ("table", "index") or not sql:
            raise BaselineError("unexpected schema object")
        # Compare the full v5 definitions, including CHECK, UNIQUE, foreign
        # keys, defaults and index expressions. Never execute snapshot DDL.
        definition = " ".join(sql.split())
        if name == "cmus" and kind == "table":
            # Only this table has historical ADD COLUMN order variants.
            # Each v5 field/constraint is a single comma-free clause.
            prefix, _, body = definition.partition("(")
            if not body.endswith(")"):
                raise BaselineError("unsupported CMU schema")
            clauses = [item.strip() for item in body[:-1].split(",")]
            movable = {"friendly_unit_alias", "description", "public_listing"}
            fixed = [c for c in clauses if c.split(" ")[0] not in movable]
            definition = (prefix, fixed, sorted(clauses))
        objects[kind, name] = definition
    return objects


def _check_schema(db):
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(
            Path(__file__).with_name("sqlite_v5.sql").read_text(encoding="utf-8")
        )
        actual = _schema(db)
        if ("table", "refresh_receipts") in actual:
            from clear.refresh_schema import SQLITE_INDEX, SQLITE_TABLE

            reference.execute(SQLITE_TABLE)
            reference.execute(SQLITE_INDEX)
        if ("table", "payment_requests") in actual:
            from clear import payment_schema

            reference.execute(payment_schema.SQLITE_TABLE)
            reference.execute(payment_schema.SQLITE_INDEX)
        expected = _schema(reference)
        if actual != expected:
            raise BaselineError("schema differs from the Clear v5 manifest")
        tables = {
            name: reference.execute(f'PRAGMA table_info("{name}")').fetchall()
            for kind, name in expected
            if kind == "table"
        }
    if db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
        raise BaselineError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise BaselineError("foreign key violation")
    version = db.execute(
        "SELECT value FROM mint_metadata WHERE key='schema_version'"
    ).fetchone()
    if version != (str(VERSION),):
        raise BaselineError("expected Clear schema version 5")
    return tables, len(expected) - len(tables)


def _count_valid_rows(db, table, columns):
    # All interpolated identifiers come from the packaged manifest.
    checks = []
    for _, name, kind, required, _, pk in columns:
        column = f'"{name}"'
        valid = f"typeof({column})='{kind.lower()}'"
        if kind == "TEXT":
            valid += f" AND instr({column},char(0))=0"
            if pk:
                valid += f" AND length({column})>0"
        if not (required or pk):
            valid = f"{column} IS NULL OR ({valid})"
        checks.append(f"({valid})")
    valid = " AND ".join(checks)
    count, invalid = db.execute(
        f'SELECT count(*), sum(NOT ({valid})) FROM "{table}"'
    ).fetchone()
    if invalid:
        raise BaselineError(f"invalid storage value in {table}")
    return count


def _check_identity(db, counts):
    if counts["treasury_state"] != 1 or counts["service_commissioning"] != 1:
        raise BaselineError("missing singleton state")
    if db.execute("""
        SELECT COUNT(*) FROM cmus
        WHERE material_kind='legacy-derived-v1'
          AND keyset_id=(SELECT value FROM mint_metadata WHERE key='keyset_id')
          AND fingerprint=(SELECT value FROM mint_metadata
                           WHERE key='keyset_fingerprint')
          AND unit=(SELECT value FROM mint_metadata WHERE key='protocol_unit')
    """).fetchone() != (1,):
        raise BaselineError("root identity binding mismatch")
    if db.execute("""
        SELECT 1 FROM cmus
        WHERE unit != 'cmu-' || fingerprint OR public_listing NOT IN (0,1)
           OR max_order<0 OR fingerprint=''
           OR NOT (
             (material_kind='legacy-derived-v1' AND encrypted_secret IS NULL
              AND keyset_id=(SELECT value FROM mint_metadata WHERE key='keyset_id'))
             OR (material_kind IN (
                'random-encrypted-v1', 'commissioning-random-encrypted-v1'
             ) AND coalesce(length(encrypted_secret),0)>0)
           ) LIMIT 1
    """).fetchone():
        raise BaselineError("invalid CMU descriptor")
    if db.execute("""
        SELECT 1 FROM service_commissioning
        WHERE state NOT IN ('bootstrapped','commissioning-pending','commissioned')
    """).fetchone():
        raise BaselineError("unknown service commissioning state")
    if db.execute("""
        SELECT 1 FROM treasurer_grants
        WHERE max_uses!=1 OR scope!='keyset:create'
           OR status NOT IN ('pending','consumed','revoked')
           OR uses!=(status='consumed')
           OR (status='consumed')!=(consumed_at IS NOT NULL)
           OR (status='consumed')!=(keyset_id IS NOT NULL)
        LIMIT 1
    """).fetchone():
        raise BaselineError("inconsistent treasurer grant")
    if db.execute("""
        SELECT 1 FROM treasury_state
        WHERE enabled NOT IN (0,1) OR (enabled=1 AND verification_id IS NULL)
        OR (verification_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM commissioning_verifications
            WHERE id=treasury_state.verification_id AND status='successful'
            AND rowid=(SELECT max(rowid) FROM commissioning_verifications)
        ))
    """).fetchone():
        raise BaselineError("inconsistent treasury verification")
    for table in (
        "commissioning_verifications",
        "mint_quotes",
        "signed_outputs",
        "spent_proofs",
        "audit_log",
    ):
        if db.execute(
            f'SELECT 1 FROM "{table}" t LEFT JOIN cmus c USING(keyset_id) '
            "WHERE c.keyset_id IS NULL LIMIT 1"
        ).fetchone():
            raise BaselineError(f"unknown CMU in {table}")


def _check_accounting(db):
    if db.execute("""
        SELECT count(*) FROM sqlite_sequence WHERE name='audit_log'
        HAVING count(*)>1 OR coalesce(max(seq),0)<(SELECT coalesce(max(id),0)
                                                  FROM audit_log)
           OR count(*)!=count(CASE WHEN typeof(seq)='integer' THEN 1 END)
    """).fetchone():
        raise BaselineError("invalid audit sequence")
    # Aggregate each ledger independently so joins cannot multiply amounts.
    if db.execute("""
        SELECT 1 FROM issue_batches b LEFT JOIN mint_quotes q ON q.id=b.quote_id
        WHERE q.id IS NULL OR b.amount<=0 LIMIT 1
    """).fetchone():
        raise BaselineError("invalid issuance batch")
    if db.execute("""
        WITH outputs AS (
            SELECT substr(operation,7) quote_id,keyset_id,sum(amount) signed
            FROM signed_outputs WHERE operation GLOB 'issue:*'
            GROUP BY operation,keyset_id
        )
        SELECT 1 FROM outputs o LEFT JOIN mint_quotes q ON o.quote_id=q.id
        WHERE q.id IS NULL OR q.keyset_id!=o.keyset_id OR q.amount_issued!=o.signed
        LIMIT 1
    """).fetchone():
        raise BaselineError("signed output or quote mismatch")
    if db.execute("""
        WITH batches AS (
            SELECT quote_id, sum(amount) issued FROM issue_batches GROUP BY quote_id
        )
        SELECT 1 FROM mint_quotes q JOIN cmus c USING(keyset_id)
        LEFT JOIN batches b ON b.quote_id=q.id
        WHERE q.unit!=c.unit OR q.amount_requested<=0 OR q.amount_issued<0
           OR q.amount_issued>q.amount_paid OR q.amount_paid>q.amount_requested
           OR q.amount_issued!=coalesce(b.issued,0) LIMIT 1
    """).fetchone():
        raise BaselineError("quote or issuance batch mismatch")
    if db.execute("""
        SELECT 1 FROM spent_proofs WHERE amount<=0 OR reason NOT IN ('swap','retire')
        UNION ALL SELECT 1 FROM signed_outputs WHERE amount<=0
          OR (operation!='swap' AND operation NOT GLOB 'issue:*')
        UNION ALL SELECT 1 FROM audit_log WHERE amount<0 LIMIT 1
    """).fetchone():
        raise BaselineError("invalid ledger entry")
    if db.execute("""
        WITH flows AS (
            SELECT keyset_id,action,amount FROM audit_log
            WHERE action IN ('issue','retire','swap')
            UNION ALL SELECT keyset_id,'quotes',amount_issued FROM mint_quotes
            UNION ALL SELECT keyset_id,
                CASE WHEN operation='swap' THEN 'swap_out' ELSE 'issue_out' END,
                amount FROM signed_outputs
            UNION ALL SELECT keyset_id,reason || '_in',amount FROM spent_proofs
        ), totals AS (
            SELECT keyset_id,
                sum(CASE WHEN action='issue' THEN amount ELSE 0 END) issued,
                sum(CASE WHEN action='retire' THEN amount ELSE 0 END) retired,
                sum(CASE WHEN action='swap' THEN amount ELSE 0 END) swapped,
                sum(CASE WHEN action='quotes' THEN amount ELSE 0 END) quoted,
                sum(CASE WHEN action='issue_out' THEN amount ELSE 0 END) signed,
                sum(CASE WHEN action='swap_in' THEN amount ELSE 0 END) swap_in,
                sum(CASE WHEN action='swap_out' THEN amount ELSE 0 END) swap_out,
                sum(CASE WHEN action='retire_in' THEN amount ELSE 0 END) retire_in
            FROM flows GROUP BY keyset_id
        )
        SELECT 1 FROM totals WHERE issued!=quoted OR issued!=signed
            OR swapped!=swap_in OR swapped!=swap_out
            OR retired!=retire_in OR retired>issued LIMIT 1
    """).fetchone():
        raise BaselineError("per-CMU ledger mismatch")


def _check_json(db):
    for table, column, expected in (
        ("cmus", "public_keys", dict),
        ("issue_batches", "signatures", list),
        ("commissioning_verifications", "evidence", dict),
    ):
        for (raw,) in db.execute(
            f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL"
        ):
            try:
                value = json.loads(raw)
            except (ValueError, RecursionError):
                raise BaselineError(f"invalid JSON in {table}") from None
            if not isinstance(value, expected) or not value:
                raise BaselineError(f"invalid JSON structure in {table}")


def _standalone(path):
    if not path.is_file() or any(
        Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise BaselineError("expected an offline standalone SQLite backup")


@contextmanager
def validated_snapshot(snapshot: Path):
    """Keep the inspected, standalone file open through offline comparison."""
    try:
        try:
            path = snapshot.resolve(strict=True)
        except RuntimeError as exc:
            raise BaselineError("cannot resolve SQLite snapshot") from exc
        _standalone(path)
        initial = path.stat()
        # Immutable mode never creates WAL sidecars. It is unsafe on live files.
        uri = path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            tables, indexes = _check_schema(db)
            counts = {
                name: _count_valid_rows(db, name, columns)
                for name, columns in tables.items()
            }
            _check_json(db)
            _check_identity(db, counts)
            _check_accounting(db)
            report = {"schema_version": VERSION, "indexes": indexes, "rows": counts}
            yield db, tables, report
            _standalone(path)
            final = path.stat()
            if (
                initial.st_ino != final.st_ino
                or initial.st_dev != final.st_dev
                or initial.st_size != final.st_size
                or initial.st_mtime_ns != final.st_mtime_ns
                or initial.st_ctime_ns != final.st_ctime_ns
            ):
                raise BaselineError("SQLite snapshot changed during validation")
    except (sqlite3.Error, OSError) as exc:
        raise BaselineError("cannot validate SQLite snapshot") from exc


def inspect_snapshot(snapshot: Path) -> dict:
    """Require an offline SQLite-native backup with no concurrent writers."""
    with validated_snapshot(snapshot) as (_, _, report):
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="offline SQLite backup only")
    try:
        report = inspect_snapshot(parser.parse_args().snapshot)
    except BaselineError as exc:
        parser.exit(1, f"Clear preflight failed: {exc}\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
