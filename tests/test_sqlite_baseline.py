"""Clear v5 contract fixtures, using only disposable mint state."""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from stroma import Keys
from test_clear import (
    OPERATOR_TOKEN,
    blinded_output,
    commission_and_enable,
    issue_proof,
    settings,
    unblind,
)

from clear.main import create_app
from clear.sqlite_baseline import BaselineError, inspect_snapshot, main
from clear.treasury_auth import build_cmu_create_envelope

AUTH = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}


def backup(config, path):
    with (
        closing(sqlite3.connect(config.database_path)) as source,
        closing(sqlite3.connect(path)) as dest,
    ):
        source.backup(dest)
    return path


@pytest.fixture
def empty(tmp_path):
    config = settings(tmp_path)
    with TestClient(create_app(config)):
        return backup(config, tmp_path / "backup ?#1.sqlite3")


def test_standalone_read_only(empty, monkeypatch, capsys):
    empty.chmod(0o400)
    before = empty.read_bytes(), empty.stat().st_mtime_ns, set(empty.parent.iterdir())
    monkeypatch.setattr(sys, "argv", ["preflight", str(empty)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result.keys() == {"schema_version", "indexes", "rows"}
    assert result["schema_version"] == 5 and result["indexes"] == 11
    assert len(result["rows"]) == 13 and result["rows"]["cmus"] == 1
    assert before == (
        empty.read_bytes(),
        empty.stat().st_mtime_ns,
        set(empty.parent.iterdir()),
    )


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_reject_sidecars(empty, suffix):
    empty.with_name(empty.name + suffix).touch()
    with pytest.raises(BaselineError, match="standalone"):
        inspect_snapshot(empty)


def test_missing_or_corrupt_file_is_private(tmp_path, monkeypatch, capsys):
    path = tmp_path / "sensitive-path"
    monkeypatch.setattr(sys, "argv", ["preflight", str(path)])
    for exists in (False, True):
        if exists:
            path.write_bytes(b"invalid-file-private-data")
        with pytest.raises(SystemExit) as error:
            main()
        assert error.value.code == 1 and path.exists() == exists
        result = capsys.readouterr()
        assert not result.out
        assert result.err == "Clear preflight failed: cannot validate SQLite snapshot\n"


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE mint_metadata SET value='6' WHERE key='schema_version'",
        "DELETE FROM mint_metadata WHERE key='keyset_id'",
        "DROP TABLE service_commissioning",
        "DELETE FROM service_commissioning",
        "DROP TABLE treasury_state; CREATE TABLE treasury_state("
        "id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, "
        "verification_id TEXT, reason TEXT NOT NULL, updated_at INTEGER NOT NULL);"
        " INSERT INTO treasury_state VALUES(1, 0, NULL, 'disabled', 1)",
        "INSERT INTO mint_quotes SELECT 'bad',keyset_id,unit,2,1,2,NULL,1,1 FROM cmus",
        "UPDATE treasury_state SET verification_id='missing'",
        "INSERT INTO treasurers VALUES('test','active',1,1,NULL);"
        " INSERT INTO treasurer_grants VALUES('id','test','keyset:create',1,1,"
        "'pending',1,1,NULL,NULL)",
        "UPDATE service_commissioning SET state='unknown'",
        "UPDATE cmus SET public_keys='not-json'",
        "UPDATE cmus SET unit='cmu-wrong'",
        "INSERT INTO sqlite_sequence VALUES('audit_log',-1)",
        "UPDATE cmus SET max_order=-1",
        "UPDATE treasury_state SET enabled=1",
        "ALTER TABLE signed_outputs ADD COLUMN extra TEXT",
        "CREATE TABLE unexpected(id INTEGER)",
        "CREATE TRIGGER extra AFTER INSERT ON cmus BEGIN SELECT 1; END",
        "DROP INDEX idx_mint_quotes_keyset; "
        "CREATE INDEX idx_mint_quotes_keyset ON mint_quotes(unit)",
        "UPDATE cmus SET public_listing=2",
        "UPDATE cmus SET treasurer_npub='missing'",
        "UPDATE cmus SET max_order='private-value'",
        "UPDATE cmus SET encrypted_secret='private-value'",
        "INSERT INTO treasury_nonces VALUES(NULL,'key','action',0)",
        "INSERT INTO treasury_nonces VALUES('n','key','action',1.25)",
        "UPDATE cmus SET friendly_name='a'||char(0)||'b'",
        "INSERT INTO issue_batches VALUES('hash','missing',1,'[]')",
        "INSERT INTO audit_log(action,keyset_id,amount,created_at) "
        "VALUES('issue','missing',1,0)",
        "INSERT INTO audit_log(action,keyset_id,amount,created_at) "
        "SELECT 'issue',keyset_id,1,0 FROM cmus",
    ],
)
def test_reject_drift_without_repair(empty, sql):
    with closing(sqlite3.connect(empty)) as db:
        db.executescript(sql)
    before = empty.read_bytes()
    with pytest.raises(BaselineError) as exc:
        inspect_snapshot(empty)
    assert "private-value" not in str(exc.value)
    assert before == empty.read_bytes()


def test_additive_cmu_order(empty):
    with closing(sqlite3.connect(empty)) as db:
        db.executescript("""
            ALTER TABLE cmus DROP COLUMN friendly_unit_alias;
            ALTER TABLE cmus ADD COLUMN friendly_unit_alias TEXT;
        """)
    assert inspect_snapshot(empty)["rows"]["cmus"] == 1


def exercise_recovery_contract(tmp_path, restore):
    config = settings(tmp_path)
    app = create_app(config)
    root = app.state.keyset
    treasurer = Keys()
    npub = treasurer.public_key_bech32()
    with TestClient(app) as client:
        commission_and_enable(client)
        store = app.state.store
        store.add_treasurer(npub)
        grant = store.grant_treasurer(npub)
        envelope = build_cmu_create_envelope(
            mint=config.mint_url,
            grant_id=grant["id"],
            name="Independent",
            unit_alias="credits",
            nsec=treasurer.private_key_bech32(),
        )
        created = client.post("/v1/treasury/cmus", json=envelope)
        assert created.status_code == 200
        other = store.keysets[created.json()["keyset_id"]]
        outstanding = store.create_quote(11, root.unit, None)
        quote = store.create_quote(12, root.unit, None)
        store.authorize_quote(quote["quote"])
        output, r = blinded_output(root, 8, "root", 17)
        request = {"quote": quote["quote"], "outputs": [output]}
        minted = client.post("/v1/mint/clear", json=request)
        assert minted.status_code == 200
        proof = unblind(root, 8, "root", r, minted.json()["signatures"][0])
        new, _ = blinded_output(root, 8, "new", 31)
        swap = {"inputs": [proof], "outputs": [new]}
        sent = client.post("/v1/swap", json=swap)
        assert sent.status_code == 200
        note = issue_proof(client, other, amount=4, secret="other")
        retired = {"inputs": [note], "memo": "private-value"}
        assert (
            client.post("/v1/operator/retire", json=retired, headers=AUTH).status_code
            == 200
        )
        snapshot = backup(config, tmp_path / "snapshot.sqlite3")
    report = inspect_snapshot(snapshot)
    assert all(report["rows"].values())
    assert "private-value" not in json.dumps(report)
    restored = restore(config, snapshot)
    with TestClient(create_app(restored)) as client:
        store = client.app.state.store
        assert store.commissioning_status()["treasury_enabled"]
        assert store.get_quote(outstanding["quote"])["amount_paid"] == 0
        assert store.get_quote(quote["quote"])["amount_issued"] == 8
        assert client.post("/v1/mint/clear", json=request).json() == minted.json()
        assert client.post("/v1/swap", json=swap).status_code == 400
        assert (
            client.post("/v1/operator/retire", json=retired, headers=AUTH).status_code
            == 400
        )
        assert client.post("/v1/treasury/cmus", json=envelope).status_code == 400
        recovered = client.post("/v1/restore", json={"outputs": [new]})
        assert recovered.json()["signatures"] == sent.json()["signatures"]
        for keyset, issued, retired_amount in [(root, 8, 0), (other, 4, 4)]:
            summary = store.summary_for_keyset(keyset.id)
            assert summary["unit"] == keyset.unit
            assert summary["issued"] == issued and summary["retired"] == retired_amount
            assert summary["outstanding"] == issued - retired_amount
    assert inspect_snapshot(snapshot) == report
    with TestClient(create_app(restored)) as client:
        recovered_note = unblind(root, 8, "new", 31, recovered.json()["signatures"][0])
        spend = {"inputs": [recovered_note], "memo": "after restore"}
        assert (
            client.post("/v1/operator/retire", json=spend, headers=AUTH).status_code
            == 200
        )
        assert (
            client.post("/v1/operator/retire", json=spend, headers=AUTH).status_code
            == 400
        )
    assert inspect_snapshot(config.database_path) == report
    return snapshot, report, root.id, other.id


def test_v5_accounting_and_recovery_contract(tmp_path):
    snapshot, report, root_id, other_id = exercise_recovery_contract(
        tmp_path, lambda config, path: replace(config, database_path=path)
    )
    assert (
        inspect_snapshot(snapshot)["rows"]["spent_proofs"]
        == report["rows"]["spent_proofs"] + 1
    )
    with closing(sqlite3.connect(snapshot)) as db, db:
        db.execute(
            "UPDATE spent_proofs SET keyset_id=? WHERE reason='retire' AND keyset_id=?",
            (root_id, other_id),
        )
    with pytest.raises(BaselineError, match="per-CMU"):
        inspect_snapshot(snapshot)


def test_latest_verification_uses_insertion_order(tmp_path):
    config = settings(tmp_path)
    with TestClient(create_app(config)) as client:
        commission_and_enable(client)
        store = client.app.state.store
        second = store.begin_commissioning_verification()
        store.fail_commissioning_verification(second["id"], "interrupted")
    with closing(sqlite3.connect(config.database_path)) as db, db:
        db.execute("UPDATE commissioning_verifications SET started_at=1")
    assert (
        inspect_snapshot(config.database_path)["rows"]["commissioning_verifications"]
        == 2
    )
    with TestClient(create_app(config)) as client:
        status = client.app.state.store.commissioning_status()
        assert status["verification"]["id"] == second["id"]
        assert status["verification"]["status"] == "failed"
        assert not status["treasury_enabled"]


def test_require_native_backup_with_committed_wal(tmp_path):
    config = settings(tmp_path)
    with TestClient(create_app(config)) as client:
        with closing(sqlite3.connect(config.database_path)) as held:
            held.execute("PRAGMA wal_autocheckpoint=0")
            held.execute("BEGIN")
            held.execute("SELECT count(*) FROM mint_quotes").fetchone()
            issue_proof(client, client.app.state.keyset)
            with pytest.raises(BaselineError, match="standalone"):
                inspect_snapshot(config.database_path)
            path = backup(config, tmp_path / "wal-backup.sqlite3")
            assert inspect_snapshot(path)["rows"]["issue_batches"] == 1
