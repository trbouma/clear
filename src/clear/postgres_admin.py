"""Explicit, one-time provisioning. Never run from the mint lifespan."""

import argparse
import os

from psycopg import sql

from clear.config import Settings
from clear.postgres import (
    APPEND,
    DDL,
    MUTABLE,
    check_schema,
    session,
    signature,
    validate_url,
)
from clear.store import SCHEMA_VERSION


def install(url, runtime_role, *, fresh=None):
    owner = validate_url(url)
    if not runtime_role or runtime_role == owner["user"]:
        raise ValueError("a separate runtime role is required")
    if fresh is not None:
        from clear.main import build_store

        if not fresh.postgres_url:
            raise ValueError("new mint requires PostgreSQL settings")
        target = validate_url(fresh.postgres_url)
        if target["user"] != runtime_role or any(
            target.get(k) != owner.get(k)
            for k in ("host", "hostaddr", "port", "dbname")
        ):
            raise ValueError("runtime and installation targets disagree")
        store = build_store(fresh)

    with session(url, write=True) as connection:
        raw = connection.raw
        if raw.execute("""
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
            """).fetchone():
            raise RuntimeError("installation requires an empty dedicated database")
        if not raw.execute(
            """
            SELECT 1 FROM pg_roles WHERE rolname=%s AND rolcanlogin AND NOT
            (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
            OR has_database_privilege(oid,current_database(),'CREATE')
            OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid)
            OR EXISTS (SELECT 1 FROM pg_namespace n WHERE
                has_schema_privilege(pg_roles.oid,n.oid,'CREATE')
                AND n.nspname !~ '^pg_'))
            """,
            (runtime_role,),
        ).fetchone():
            raise RuntimeError("require an unprivileged PostgreSQL login")
        raw.execute("CREATE SCHEMA clear_mint")
        raw.execute("REVOKE ALL ON SCHEMA clear_mint FROM PUBLIC")
        raw.execute("SET LOCAL search_path = clear_mint, pg_catalog, pg_temp")
        raw.execute(DDL.read_text())
        if fresh is not None:
            connection.execute(
                "INSERT INTO mint_metadata(key,value) VALUES (?,?)",
                ("schema_version", str(SCHEMA_VERSION)),
            )
            store._bind_mint_identity(connection)
            store._bind_mint_service_identity(connection)
            store._seed_mint(connection)
        raw.execute("SET LOCAL search_path = pg_catalog, clear_mint, pg_temp")
        raw.execute("INSERT INTO storage_revision VALUES (1,%s)", (signature(raw),))
        role = sql.Identifier(runtime_role)
        for grant in (
            "GRANT USAGE ON SCHEMA clear_mint TO {}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA clear_mint TO {}",
            "GRANT USAGE ON ALL SEQUENCES IN SCHEMA clear_mint TO {}",
        ):
            raw.execute(sql.SQL(grant).format(role))
        for operation, tables in (
            ("INSERT", MUTABLE | APPEND),
            ("UPDATE", MUTABLE | {"treasury_state"}),
        ):
            raw.execute(
                sql.SQL("GRANT {} ON {} TO {}").format(
                    sql.SQL(operation),
                    sql.SQL(",").join(map(sql.Identifier, sorted(tables))),
                    role,
                )
            )


def _extension_owner(raw, runtime_role):
    from clear.postgres import check_revision

    check_revision(raw)
    if not raw.execute(
        """
        SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
        WHERE n.nspname='clear_mint' AND r.rolname=current_user
        AND NOT r.rolsuper AND current_user <> %s
        AND has_table_privilege(%s, 'clear_mint.spent_proofs', 'INSERT')
    """,
        (runtime_role, runtime_role),
    ).fetchone():
        raise RuntimeError("require Clear schema owner and existing runtime role")


def install_payments(url, runtime_role):
    """Install the optional payment inbox separately from treasury quotes."""
    from clear.payment_schema import COLUMNS

    with session(url, write=True) as connection:
        raw = connection.raw
        _extension_owner(raw, runtime_role)
        raw.execute("CREATE SCHEMA clear_payments")
        raw.execute("REVOKE ALL ON SCHEMA clear_payments FROM PUBLIC")
        raw.execute(f"CREATE TABLE clear_payments.requests {COLUMNS}")
        raw.execute(
            "CREATE INDEX payment_expiry ON clear_payments.requests(state, expires)"
        )
        raw.execute("REVOKE ALL ON clear_payments.requests FROM PUBLIC")
        role = sql.Identifier(runtime_role)
        raw.execute(sql.SQL("GRANT USAGE ON SCHEMA clear_payments TO {}").format(role))
        raw.execute(
            sql.SQL(
                "GRANT SELECT, INSERT, UPDATE(state,event,sealed) "
                "ON clear_payments.requests TO {}"
            ).format(role)
        )


def install_refresh(url, runtime_role):
    """Add only the optional receipt schema to a provisioned Clear ledger."""
    from clear.refresh_schema import COLUMNS

    with session(url, write=True) as connection:
        raw = connection.raw
        _extension_owner(raw, runtime_role)
        raw.execute("CREATE SCHEMA clear_refresh")
        raw.execute("REVOKE ALL ON SCHEMA clear_refresh FROM PUBLIC")
        raw.execute(f"CREATE TABLE clear_refresh.receipts {COLUMNS}")
        raw.execute("CREATE INDEX refresh_expiry ON clear_refresh.receipts(expires)")
        raw.execute("REVOKE ALL ON clear_refresh.receipts FROM PUBLIC")
        role = sql.Identifier(runtime_role)
        raw.execute(sql.SQL("GRANT USAGE ON SCHEMA clear_refresh TO {}").format(role))
        raw.execute(
            sql.SQL(
                "GRANT SELECT, INSERT, DELETE ON clear_refresh.receipts TO {}"
            ).format(role)
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("install-refresh")
    commands.add_parser("install-payments")
    commands.add_parser("init").add_argument(
        "--new-mint",
        action="store_true",
        help="seed a brand new mint only, never for existing credits",
    )
    args = parser.parse_args()
    try:
        if args.command == "install-payments":
            install_payments(
                os.environ["CLEAR_MIGRATION_DATABASE_URL"],
                os.environ["CLEAR_POSTGRES_RUNTIME_ROLE"],
            )
            print("Installed optional Clear payment requests")
        elif args.command == "install-refresh":
            install_refresh(
                os.environ["CLEAR_MIGRATION_DATABASE_URL"],
                os.environ["CLEAR_POSTGRES_RUNTIME_ROLE"],
            )
            print("Installed optional Clear refresh receipts")
        elif args.command == "init":
            install(
                os.environ["CLEAR_MIGRATION_DATABASE_URL"],
                os.environ["CLEAR_POSTGRES_RUNTIME_ROLE"],
                fresh=Settings.from_env() if args.new_mint else None,
            )
            print(
                "Installed Clear revision 1",
                "with new mint" if args.new_mint else "without mint data",
            )
        else:
            with session(os.environ["CLEAR_POSTGRES_URL"], write=False) as connection:
                check_schema(connection.raw)
            print("Clear PostgreSQL revision and runtime grants verified")
    except (RuntimeError, ValueError, KeyError) as exc:
        raise SystemExit(f"Clear provisioning failed ({exc})") from None


if __name__ == "__main__":
    main()
