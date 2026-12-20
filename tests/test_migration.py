"""Offline transfer and recovery using synthetic identities only."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from urllib.parse import urlparse

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_clear import commission_and_enable, settings
from test_sqlite_baseline import exercise_recovery_contract

from clear import migration
from clear.main import create_app
from clear.migration import MigrationError, snapshot, transfer
from clear.postgres import session
from clear.postgres_admin import install
from clear.sqlite_baseline import BaselineError, inspect_snapshot


def run_transfer(path, owner, *, write=False):
    return transfer(path, owner, database=urlparse(owner).path[1:], write=write)


@pytest.fixture
def source(tmp_path):
    config = settings(tmp_path)
    with TestClient(create_app(config)) as client:
        store = client.app.state.store
        store.create_quote(9, store.keyset.unit, "Été • 🟠\n\t\\N")
    return config.database_path


def test_snapshot_wal_and_no_overwrite(source, tmp_path):
    path = tmp_path / "snapshot ?#.db"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE mint_quotes SET memo='committed'")
        writer.commit()
        writer.execute("UPDATE mint_quotes SET memo='uncommitted'")
        assert source.with_name(source.name + "-wal").stat().st_size > 0
        assert snapshot(source, path) == inspect_snapshot(path)
        assert writer.execute("SELECT memo FROM mint_quotes").fetchone() == (
            "uncommitted",
        )
        writer.rollback()
    assert path.stat().st_mode & 0o077 == 0
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT memo FROM mint_quotes").fetchone() == ("committed",)
    with pytest.raises(MigrationError, match="already exists"):
        snapshot(source, path)


def test_snapshot_rejects_invalid_inputs(source, tmp_path):
    path = tmp_path / "copy.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE mint_quotes SET amount_paid=20")
    with pytest.raises(BaselineError):
        snapshot(source, path)
    assert not path.exists()
    path.parent.joinpath("copy.db-wal").touch()
    with pytest.raises(MigrationError, match="sidecar"):
        snapshot(source, path)


def test_recovery_after_import_and_pg_restore(target, restore_target, tmp_path):
    def migrate(config, source):
        owner, runtime = target
        install(owner, "mint")
        expected = inspect_snapshot(source)
        assert run_transfer(source, owner, write=True) == expected
        assert run_transfer(source, owner) == expected
        # Keep the archive inside the private test directory. Never pass
        # production credentials to subprocesses.
        archive = tmp_path / "test.dump"
        subprocess.run(["pg_dump", "-Fc", "-f", archive, owner], check=True)
        destination, restored = restore_target
        subprocess.run(
            [
                "pg_restore",
                "--exit-on-error",
                "--single-transaction",
                "-d",
                destination,
                archive,
            ],
            check=True,
        )
        assert run_transfer(source, destination) == expected
        with TestClient(create_app(runtime)) as client:
            assert client.app.state.store.commissioning_status()["treasury_enabled"]
        return restored

    path, report, _, _ = exercise_recovery_contract(tmp_path, migrate)
    assert run_transfer(path, target[0]) == report
    with pytest.raises(MigrationError, match="row difference"):
        run_transfer(path, restore_target[0])


def test_transfer_guards_and_differences(target, source, tmp_path):
    owner, config = target
    install(owner, "mint")
    path = tmp_path / "ledger"
    snapshot(source, path)
    with pytest.raises(MigrationError, match="database name"):
        transfer(path, owner, database="wrong", write=True)
    with pytest.raises(MigrationError, match="owner"):
        run_transfer(path, config.postgres_url, write=True)
    with psycopg.connect(owner), pytest.raises(MigrationError, match="isolated"):
        run_transfer(path, owner, write=True)
    run_transfer(path, owner, write=True)
    with pytest.raises(MigrationError, match="already contains"):
        run_transfer(path, owner, write=True)
    with session(owner, write=True) as conn:
        conn.execute("UPDATE mint_quotes SET memo=NULL")
    with pytest.raises(MigrationError, match="mint_quotes"):
        run_transfer(path, owner)


def test_failed_compare_rolls_back_rows_and_sequences(
    target, source, tmp_path, monkeypatch
):
    owner, _ = target
    install(owner, "mint")
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("INSERT INTO sqlite_sequence VALUES ('audit_log',420)")
    path = tmp_path / "ledger"
    snapshot(source, path)
    compare = migration._compare

    def corrupt(db, raw, tables, sequences):
        raw.execute("DELETE FROM mint_quotes")
        compare(db, raw, tables, sequences)

    with monkeypatch.context() as patch:
        patch.setattr(migration, "_compare", corrupt)
        with pytest.raises(MigrationError, match="mint_quotes"):
            run_transfer(path, owner, write=True)
    run_transfer(path, owner, write=True)
    with session(owner, write=True) as conn:
        row = conn.execute("SELECT nextval('audit_log_id_seq') AS n").fetchone()
        assert row["n"] == 421
    with pytest.raises(MigrationError, match="sequence"):
        run_transfer(path, owner)


def test_tied_verification_order_and_sequence(target, tmp_path):
    owner, runtime = target
    config = settings(tmp_path)
    with TestClient(create_app(config)) as client:
        commission_and_enable(client)
        store = client.app.state.store
        latest = store.begin_commissioning_verification()
        store.fail_commissioning_verification(latest["id"], "test")
    with closing(sqlite3.connect(config.database_path)) as db, db:
        db.execute("UPDATE commissioning_verifications SET started_at=1")
        db.execute(
            "UPDATE commissioning_verifications SET rowid=90 WHERE id=?",
            (latest["id"],),
        )
    path = tmp_path / "ledger"
    snapshot(config.database_path, path)
    install(owner, "mint")
    run_transfer(path, owner, write=True)
    with TestClient(create_app(runtime)) as client:
        store = client.app.state.store
        status = store.commissioning_status()
        assert status["verification"]["id"] == latest["id"]
        assert not status["treasury_enabled"]
        store.begin_commissioning_verification()
    with session(owner, write=False) as conn:
        row = conn.execute(
            "SELECT max(verification_order) AS n FROM commissioning_verifications"
        ).fetchone()
        assert row["n"] == 91


def test_commands(source, target, tmp_path, monkeypatch, capsys):
    owner, _ = target
    install(owner, "mint")
    path = tmp_path / "ledger"
    monkeypatch.setenv("CLEAR_MIGRATION_DATABASE_URL", owner)
    database = urlparse(owner).path[1:]
    for op, args in [
        ("snapshot", [str(source), str(path)]),
        ("import", [str(path), "--database", database]),
        ("compare", [str(path), "--database", database]),
    ]:
        monkeypatch.setattr(sys, "argv", ["migration", op, *args])
        migration.main()
        out = capsys.readouterr().out
        assert owner not in out and "Été" not in out
        assert len(json.loads(out)["rows"]) == 13


def test_racing_grant_and_authorization_nonce(ready):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from stroma import Keys

    from clear.treasury_auth import (
        build_cmu_create_envelope,
        build_quote_authorize_envelope,
    )

    treasurer = Keys()
    npub = treasurer.public_key_bech32()
    nsec = treasurer.private_key_bech32()
    with TestClient(create_app(ready)) as a, TestClient(create_app(ready)) as b:
        commission_and_enable(a)
        store = a.app.state.store
        store.add_treasurer(npub)
        grant = store.grant_treasurer(npub)

        def race(route, requests):
            barrier = Barrier(2)

            def send(i):
                barrier.wait(timeout=5)
                return (a, b)[i].post(route, json=requests[i])

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(send, range(2)))
            assert sorted(r.status_code for r in results) == [200, 400]
            return next(r.json() for r in results if r.status_code == 200)

        envelopes = [
            build_cmu_create_envelope(
                mint=ready.mint_url, grant_id=grant["id"], name=f"test-{i}", nsec=nsec
            )
            for i in range(2)
        ]
        unit = race("/v1/treasury/cmus", envelopes)["unit"]
        quote = store.create_quote(3, unit, None)["quote"]
        envelope = build_quote_authorize_envelope(
            mint=ready.mint_url, quote_id=quote, nsec=nsec
        )
        result = race(f"/v1/treasury/quotes/{quote}/authorize", [envelope, envelope])
        assert result["amount_paid"] == 3
        with session(ready.postgres_url, write=False) as conn:
            assert (
                conn.execute("SELECT count(*) AS n FROM treasury_nonces").fetchone()[
                    "n"
                ]
                == 2
            )
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM cmus WHERE treasurer_npub=?", (npub,)
                ).fetchone()["n"]
                == 1
            )


def test_cross_process_discovery(ready):
    from dataclasses import asdict

    from stroma import Keys

    with TestClient(create_app(ready, surface="public")) as public:
        # A second interpreter has no access to the first Store's keyset cache.
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                """
import json,sys
from clear.config import Settings
from clear.main import build_store
settings, npub = json.load(sys.stdin)
store = build_store(Settings(**settings))
store.initialize()
store.add_treasurer(npub)
grant = store.grant_treasurer(npub)
print(store.create_cmu(grant["id"], "second process")["unit"])
""",
            ],
            input=json.dumps([asdict(ready), Keys().public_key_bech32()]),
            text=True,
            capture_output=True,
            check=True,
            timeout=20,
        )
        unit = result.stdout.strip()
        response = public.post("/v1/mint/quote/clear", json={"amount": 1, "unit": unit})
        assert response.status_code == 200
        assert response.json()["unit"] == unit


def test_reordered_cmu_columns_and_changed_snapshot(
    target, source, tmp_path, monkeypatch
):
    with closing(sqlite3.connect(source)) as db:
        db.executescript("""
            ALTER TABLE cmus DROP COLUMN friendly_unit_alias;
            ALTER TABLE cmus ADD COLUMN friendly_unit_alias TEXT;
            UPDATE cmus SET friendly_unit_alias='crédits', description='independent';
        """)
    owner, _ = target
    path = tmp_path / "ledger"
    snapshot(source, path)
    install(owner, "mint")
    original = migration._compare

    def replace_file(*args):
        original(*args)
        replacement = tmp_path / "replacement"
        replacement.write_bytes(path.read_bytes())
        replacement.replace(path)

    with monkeypatch.context() as patch:
        patch.setattr(migration, "_compare", replace_file)
        with pytest.raises(BaselineError, match="changed"):
            run_transfer(path, owner, write=True)
    run_transfer(path, owner, write=True)
    with session(owner, write=False) as conn:
        row = conn.execute(
            "SELECT friendly_unit_alias,description FROM cmus"
        ).fetchone()
        assert row == {"friendly_unit_alias": "crédits", "description": "independent"}


def test_private_diagnostics_and_exclusive_destination(
    source, tmp_path, monkeypatch, capsys
):
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o755)
    with pytest.raises(MigrationError, match="private"):
        snapshot(source, directory / "snapshot")
    monkeypatch.setenv(
        "CLEAR_MIGRATION_DATABASE_URL", "postgresql://mint:do-not-print@/invalid"
    )
    monkeypatch.setattr(
        sys, "argv", ["migration", "import", str(source), "--database", "test"]
    )
    with pytest.raises(SystemExit) as error:
        migration.main()
    assert error.value.code != 0
    captured = capsys.readouterr()
    assert not captured.out and "do-not-print" not in captured.err
    assert str(source) not in captured.err


def test_unrelated_database_cannot_receive_import(target, source, tmp_path):
    owner, _ = target
    install(owner, "mint")
    path = tmp_path / "ledger"
    snapshot(source, path)
    with session(owner, write=True) as conn:
        conn.execute("CREATE TABLE public.other(id integer)")
    with pytest.raises(MigrationError, match="dedicated"):
        run_transfer(path, owner, write=True)
