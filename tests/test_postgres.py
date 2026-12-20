"""Opt in with CLEAR_TEST_POSTGRES=1. Never use a configured server or mint."""

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
import test_clear as contracts
from fastapi.testclient import TestClient
from psycopg import sql

from clear.main import build_store, create_app
from clear.postgres import StorageError, check_schema, session
from clear.postgres_admin import install


@pytest.fixture(scope="module")
def cluster():
    if os.getenv("CLEAR_TEST_POSTGRES") != "1":
        pytest.skip("set CLEAR_TEST_POSTGRES=1 for a temporary local cluster")
    # Never inherit a workstation's remote libpq routing or service settings.
    with pytest.MonkeyPatch.context() as patch:
        for key in list(os.environ):
            if key.startswith("PG"):
                patch.delenv(key)
        with isolated_cluster() as server:
            yield server


@contextmanager
def isolated_cluster():
    with tempfile.TemporaryDirectory(prefix="clearpg-", dir="/tmp") as folder:
        data = folder + "/db"
        subprocess.run(
            [
                "initdb",
                "-D",
                data,
                "--no-locale",
                "-E",
                "UTF8",
                "-A",
                "trust",
                "-U",
                "postgres",
            ],
            check=True,
        )
        control = ["pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [
                *control,
                "-l",
                folder + "/log",
                "-o",
                f"-F -k {folder} -c listen_addresses='' -p 55398",
                "start",
            ],
            check=True,
        )
        try:

            def url(user, db):
                return f"postgresql://{user}@/{db}?host={folder}&port=55398"

            with psycopg.connect(url("postgres", "postgres"), autocommit=True) as admin:
                admin.execute("CREATE ROLE installer LOGIN")
                admin.execute("CREATE ROLE mint LOGIN")
                yield admin, url
        finally:
            subprocess.run([*control, "-m", "fast", "stop"], check=True)


@pytest.fixture
def target(cluster, tmp_path):
    admin, url = cluster
    name = "test_" + uuid4().hex
    admin.execute(
        sql.SQL("CREATE DATABASE {} OWNER installer").format(sql.Identifier(name))
    )
    with psycopg.connect(url("postgres", name)) as db:
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    config = replace(
        contracts.settings(tmp_path), database_path=None, postgres_url=url("mint", name)
    )
    return url("installer", name), config


@pytest.fixture
def ready(target):
    owner, config = target
    install(owner, "mint", fresh=config)
    return config


def test_provisioning(target, tmp_path):
    owner, config = target
    with pytest.raises(StorageError):
        build_store(config).initialize()
    install(owner, "mint")
    with session(config.postgres_url, write=False) as conn:
        check_schema(conn.raw)
    with pytest.raises(RuntimeError, match="identity"):
        build_store(config).initialize()
    with pytest.raises(RuntimeError, match="empty"):
        install(owner, "mint", fresh=config)
    assert not (tmp_path / "clear.sqlite3").exists()


def test_guards(ready, target):
    owner, _ = target
    build_store(ready).initialize()
    for changes in ({"master_secret": "x" * 32}, {"mint_service_nsec": None}):
        with pytest.raises(RuntimeError, match="identity"):
            build_store(replace(ready, **changes)).initialize()
    with pytest.raises(StorageError, match="unsafe"):
        build_store(replace(ready, postgres_url=owner)).initialize()
    with pytest.raises(StorageError):
        with session(ready.postgres_url, write=True) as conn:
            conn.execute("DELETE FROM mint_metadata")
    with session(owner, write=True) as conn:
        conn.execute("DROP INDEX clear_mint.idx_mint_quotes_keyset")
    with pytest.raises(StorageError, match="incompatible"):
        build_store(ready).initialize()


@pytest.mark.parametrize(
    "case",
    [
        contracts.test_authorized_issuance_is_idempotent,
        contracts.test_blinded_output_cannot_be_issued_by_two_quotes,
        contracts.test_issue_swap_check_state_and_retire,
        contracts.test_treasury_enablement_survives_restart_and_can_be_disabled,
        contracts.test_operator_metrics_distinguish_supply_from_proof_state,
        contracts.test_created_cmu_can_issue_and_retire_independently,
        contracts.test_running_store_refreshes_externally_created_cmu,
        contracts.test_treasurer_can_authorize_quote_for_bound_cmu,
        contracts.test_operator_grant_requires_active_treasurer_and_is_single_use,
        contracts.test_treasurer_selects_cmu_when_multiple_are_active,
    ],
)
def test_ledger_contract(ready, case, tmp_path, monkeypatch):
    original = contracts.settings

    def configured(path, **kwargs):
        return replace(
            original(path, **kwargs),
            database_path=None,
            postgres_url=ready.postgres_url,
        )

    monkeypatch.setattr(contracts, "settings", configured)
    case(tmp_path)


def test_concurrent_swap_and_restore(ready):
    apps = [create_app(ready), create_app(ready, surface="public")]
    key = apps[0].state.keyset
    with TestClient(apps[0]) as a, TestClient(apps[1]) as b:
        proof = contracts.issue_proof(a, key)
        outputs = [
            contracts.blinded_output(key, 8, str(i), 23 + i)[0] for i in range(2)
        ]
        barrier = Barrier(2)

        def spend(i):
            barrier.wait(timeout=5)
            return (a, b)[i].post(
                "/v1/swap", json={"inputs": [proof], "outputs": [outputs[i]]}
            )

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(spend, range(2)))
        assert sorted(r.status_code for r in results) == [200, 400]
        winner = next(r for r in results if r.status_code == 200)
    with TestClient(create_app(ready)) as client:
        restored = client.post("/v1/restore", json={"outputs": outputs}).json()
        assert restored["signatures"] == winner.json()["signatures"]


@pytest.mark.parametrize("retry", [True, False])
def test_concurrent_issuance(ready, retry):
    app = create_app(ready)
    key = app.state.keyset
    with TestClient(app) as a, TestClient(create_app(ready)) as b:
        quote = a.post(
            "/v1/mint/quote/clear", json={"amount": 8, "unit": key.unit}
        ).json()["quote"]
        a.post(
            f"/v1/operator/quotes/{quote}/authorize",
            headers={"Authorization": f"Bearer {contracts.OPERATOR_TOKEN}"},
        ).raise_for_status()
        barrier = Barrier(2)

        def issue(i):
            n = 0 if retry else i
            output = contracts.blinded_output(key, 8, str(n), 23 + n)[0]
            barrier.wait(timeout=5)
            return (a, b)[i].post(
                "/v1/mint/clear", json={"quote": quote, "outputs": [output]}
            )

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(issue, range(2)))
        assert sorted(r.status_code for r in results) == [200, 200 if retry else 400]
        if retry:
            assert results[0].json() == results[1].json()
        assert a.get(f"/v1/mint/quote/clear/{quote}").json()["amount_issued"] == 8
    with session(ready.postgres_url, write=False) as conn:
        assert (
            conn.execute("SELECT COUNT(*) AS n FROM issue_batches").fetchone()["n"] == 1
        )
        amount = conn.execute(
            "SELECT SUM(amount) AS total FROM signed_outputs"
        ).fetchone()["total"]
        assert type(amount) is int and amount == 8


def test_atomic_failure(ready, monkeypatch):
    app = create_app(ready)
    key = app.state.keyset
    with TestClient(app) as client:
        proof = contracts.issue_proof(client, key)
        output = contracts.blinded_output(key, 8, "after", 23)[0]
        swap = {"inputs": [proof], "outputs": [output]}

        def fail(*args, **kwargs):
            raise StorageError("sensitive diagnostic")

        with monkeypatch.context() as patch:
            patch.setattr(app.state.store, "_audit", fail)
            result = client.post("/v1/swap", json=swap)
            assert result.status_code == 503
            assert "sensitive" not in result.text
        assert (
            client.post("/v1/restore", json={"outputs": [output]}).json()["outputs"]
            == []
        )
        assert client.post("/v1/swap", json=swap).status_code == 200


def test_verification_order_and_audit(ready):
    with TestClient(create_app(ready)) as client:
        contracts.commission_and_enable(client)
        store = client.app.state.store
        second = store.begin_commissioning_verification()
        store.fail_commissioning_verification(second["id"], "interrupted")
    with session(ready.postgres_url, write=True) as conn:
        conn.execute("UPDATE commissioning_verifications SET started_at=1")
        rows = conn.execute(
            "SELECT verification_order FROM commissioning_verifications "
            "ORDER BY verification_order"
        )
        assert [r["verification_order"] for r in rows] == [1, 2]
        rows = conn.execute("SELECT id FROM audit_log ORDER BY id")
        ids = [r["id"] for r in rows]
        assert len(ids) > 1 and ids == sorted(set(ids))
    with TestClient(create_app(ready)) as client:
        status = client.app.state.store.commissioning_status()
        assert status["verification"]["id"] == second["id"]
        assert not status["treasury_enabled"]


def test_writer_lock_and_read_only_transactions(ready):
    with session(ready.postgres_url, write=True) as first:
        assert (
            first.execute("SHOW transaction_isolation").fetchone()[
                "transaction_isolation"
            ]
            == "read committed"
        )
        with session(ready.postgres_url, write=False) as second:
            assert (
                second.execute("SHOW transaction_read_only").fetchone()[
                    "transaction_read_only"
                ]
                == "on"
            )
            assert (
                second.execute("SHOW transaction_isolation").fetchone()[
                    "transaction_isolation"
                ]
                == "repeatable read"
            )
        with psycopg.connect(ready.postgres_url) as other:
            from clear.postgres import WRITER_LOCK

            assert not other.execute(
                "SELECT pg_try_advisory_xact_lock(%s)", (WRITER_LOCK,)
            ).fetchone()[0]


def test_admin_cli(target, monkeypatch, tmp_path, capsys):
    import sys

    from clear.postgres_admin import main

    owner, config = target
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "CLEAR_MASTER_SECRET": config.master_secret,
        "CLEAR_OPERATOR_TOKEN": config.operator_token,
        "CLEAR_STORAGE": "postgresql",
        "CLEAR_DATABASE": "",
        "CLEAR_POSTGRES_URL": config.postgres_url,
        "CLEAR_MIGRATION_DATABASE_URL": owner,
        "CLEAR_POSTGRES_RUNTIME_ROLE": "mint",
        "CLEAR_MAX_ORDER": str(config.max_order),
        "CLEAR_MINT_SERVICE_NSEC": config.mint_service_nsec,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["clear.postgres_admin", "init", "--new-mint"])
    main()
    monkeypatch.delenv("CLEAR_MIGRATION_DATABASE_URL")
    monkeypatch.setattr(sys, "argv", ["clear.postgres_admin", "check"])
    main()
    out = capsys.readouterr().out
    assert "verified" in out and config.postgres_url not in out
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        assert not client.app.state.store.commissioning_status()["treasury_enabled"]
