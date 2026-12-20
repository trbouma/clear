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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("init").add_argument(
        "--new-mint",
        action="store_true",
        help="seed a brand new mint only, never for existing credits",
    )
    args = parser.parse_args()
    try:
        if args.command == "init":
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
