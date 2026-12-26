"""Offline Clear v5 snapshot, one-way import and exact comparison."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from tempfile import TemporaryDirectory

from clear.sqlite_baseline import BaselineError, inspect_snapshot, validated_snapshot


class MigrationError(ValueError):
    """Only fixed diagnostics and manifest table names are safe to print."""


def snapshot(source: Path, destination: Path):
    """Use SQLite backup, including committed WAL pages. Never replace a file."""
    source = source.resolve(strict=True)
    folder = destination.parent.resolve(strict=True)
    if not source.is_file():
        raise MigrationError("expected a SQLite database file")
    if folder.stat().st_mode & 0o077:
        raise MigrationError("snapshot directory must be private (0700)")
    if any(
        os.path.lexists(str(destination) + suffix)
        for suffix in ("", "-wal", "-shm", "-journal")
    ):
        raise MigrationError("snapshot destination or sidecar already exists")
    with TemporaryDirectory(dir=folder) as work:
        temp = Path(work) / "ledger.sqlite3"
        temp.touch(mode=0o600)
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(temp)) as backup,
        ):
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")

            def progress(status, remaining, total):
                if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise MigrationError("SQLite source busy")

            db.backup(backup, pages=512, progress=progress)
            backup.execute("PRAGMA journal_mode=DELETE")
        report = inspect_snapshot(temp)
        os.link(temp, destination)
    return report


def _target(raw, tables, write):
    from clear.postgres import check_revision

    if not raw.execute("""
        SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
        WHERE n.nspname='clear_mint' AND r.rolname=current_user
        AND NOT r.rolsuper AND current_setting('server_encoding')='UTF8'
        """).fetchone():
        raise MigrationError("use the dedicated UTF-8 schema owner")
    if raw.execute("""
        SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
        AND pid<>pg_backend_pid()
        AND (backend_type IS NULL OR backend_type='client backend')
        """).fetchone():
        raise MigrationError("target must be isolated from other clients")
    if raw.execute("""
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname NOT IN
              ('information_schema','clear_mint') AND c.relkind IN ('r','p','f','m')
        """).fetchone():
        raise MigrationError("target must be a dedicated Clear database")
    if write:
        # The session already holds the same advisory lock as Clear writers.
        # Keep independent SQL clients out until comparison and commit finish.
        names = ", ".join(f'clear_mint."{name}"' for name in tables)
        raw.execute(
            f"LOCK TABLE clear_mint.storage_revision, {names} IN ACCESS EXCLUSIVE MODE"
        )
    check_revision(raw)
    if raw.execute("""
        SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        WHERE c.relnamespace='clear_mint'::regnamespace
        AND (NOT t.tgisinternal OR t.tgenabled!='O')
        """).fetchone():
        raise MigrationError("unexpected trigger configuration")
    if raw.execute("""
        SELECT 1 FROM pg_sequences WHERE schemaname='clear_mint'
        AND (increment_by<>1 OR cycle OR cache_size<>1 OR start_value<>1
             OR min_value<>1 OR max_value<>9223372036854775807)
        """).fetchone():
        raise MigrationError("unexpected identity sequence configuration")
    if write:
        for name in tables:
            if raw.execute(f'SELECT 1 FROM clear_mint."{name}" LIMIT 1').fetchone():
                raise MigrationError("target already contains mint data")


def _sequences(db):
    audit = db.execute(
        "SELECT coalesce(max(seq),0) FROM sqlite_sequence WHERE name='audit_log'"
    ).fetchone()[0]
    order = db.execute(
        "SELECT coalesce(max(rowid),0) FROM commissioning_verifications"
    ).fetchone()[0]
    return {
        "audit_log_id_seq": audit + 1,
        "commissioning_verifications_verification_order_seq": order + 1,
    }


def _verify_sequences(raw, expected):
    for name, value in expected.items():
        row = raw.execute(
            f'SELECT last_value,is_called FROM clear_mint."{name}"'
        ).fetchone()
        if row["is_called"] or row["last_value"] != value:
            raise MigrationError("identity sequence mismatch")


def _queries(name, fields):
    # Names, types and primary keys come only from the packaged v5 manifest.
    columns = [f'"{f[1]}"' for f in fields]
    pk = next(f for f in fields if f[5])
    order = f'"{pk[1]}"'
    source = columns.copy()
    if name == "commissioning_verifications":
        source.append("rowid")
        columns.append("verification_order")
    source_sql = f'SELECT {", ".join(source)} FROM "{name}" ORDER BY {order}'
    if pk[2] == "TEXT":
        source_sql += " COLLATE BINARY"
        order += ' COLLATE "C"'
    target = f'clear_mint."{name}"'
    names = ", ".join(columns)
    return (
        source_sql,
        f"COPY {target} ({names}) FROM STDIN",
        f"SELECT {names} FROM {target} ORDER BY {order}",
    )


def _copy(db, raw, tables, sequences):
    _verify_sequences(raw, dict.fromkeys(sequences, 1))
    with raw.cursor() as cursor:
        for name, fields in tables.items():
            source, copy, _ = _queries(name, fields)
            with cursor.copy(copy) as stream:
                for row in db.execute(source):
                    stream.write_row(row)
    for name, value in sequences.items():
        if not 1 <= value <= 2**63 - 1:
            raise MigrationError("invalid or exhausted source sequence")
        # RESTART rolls back with COPY. setval would survive a failed import.
        raw.execute(f'ALTER SEQUENCE clear_mint."{name}" RESTART WITH {value}')


def _compare(db, raw, tables, sequences):
    from psycopg.rows import tuple_row

    for name, fields in tables.items():
        source, _, target = _queries(name, fields)
        with raw.cursor(name="compare_rows", row_factory=tuple_row) as cursor:
            cursor.execute(target)
            for left, right in zip_longest(db.execute(source), cursor):
                if left != right:
                    raise MigrationError(f"row difference in {name}")
    _verify_sequences(raw, sequences)


def transfer(path: Path, url: str, *, database: str, write: bool):
    """Default CLI compare uses a read-only snapshot of the isolated target."""
    from clear.postgres import session, validate_url

    if validate_url(url)["dbname"] != database or database in (
        "postgres",
        "template0",
        "template1",
    ):
        raise MigrationError("expected a matching dedicated database name")
    with session(url, write=write) as conn:
        raw = conn.raw
        if raw.info.dbname != database:
            raise MigrationError("unexpected target database")
        with validated_snapshot(path) as (db, tables, report):
            if "payment_requests" in tables:
                if report["rows"]["payment_requests"]:
                    raise MigrationError("preserve payment requests before transfer")
                tables.pop("payment_requests")
            if "refresh_receipts" in tables:
                if report["rows"]["refresh_receipts"]:
                    raise MigrationError("drain refresh receipts before transfer")
                # Only the empty optional extension is omitted. Install it on
                # PostgreSQL after the core ledger comparison succeeds.
                tables.pop("refresh_receipts")
            _target(raw, tables, write)
            sequences = _sequences(db)
            if write:
                _copy(db, raw, tables, sequences)
            _compare(db, raw, tables, sequences)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("snapshot")
    capture.add_argument("source", type=Path)
    capture.add_argument("destination", type=Path)
    for name in ("import", "compare"):
        sub = commands.add_parser(name)
        sub.add_argument("snapshot", type=Path)
        sub.add_argument(
            "--database", required=True, help="expected dedicated database name"
        )
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            report = snapshot(args.source, args.destination)
        else:
            url = os.environ.get("CLEAR_MIGRATION_DATABASE_URL")
            if not url:
                raise MigrationError("set CLEAR_MIGRATION_DATABASE_URL")
            report = transfer(
                args.snapshot,
                url,
                database=args.database,
                write=args.command == "import",
            )
    except (BaselineError, MigrationError) as exc:
        parser.exit(1, f"Clear {args.command} failed: {exc}\n")
    except (ValueError, RuntimeError, OSError, sqlite3.Error, OverflowError):
        parser.exit(
            1, f"Clear {args.command} failed. Check files, target and permissions.\n"
        )
    print(json.dumps({"operation": args.command, **report}, sort_keys=True))


if __name__ == "__main__":
    main()
