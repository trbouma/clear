"""Refresh contracts use only disposable mints and credits."""

import base64
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import cbor2
import pytest
from fastapi.testclient import TestClient
from test_clear import OPERATOR_TOKEN, blinded_output, issue_proof, settings

from clear import refresh
from clear.main import create_app
from clear.postgres_admin import install_refresh
from clear.tokens import decode_token_v4, encode_token_v4


def encode(key, *proofs, mint="https://clear.example", unit=None):
    return encode_token_v4(mint=mint, unit=unit or key.unit, proofs=list(proofs))


def post(client, token, retry=None):
    reply = client.post(
        refresh.PATH,
        json={"token": token},
        headers={"Idempotency-Key": retry or secrets.token_hex(32)},
    )
    assert reply.headers["cache-control"] == "no-store"
    return reply


def swap(client, key, proof):
    output, _ = blinded_output(key, proof["amount"], secrets.token_hex(), 31)
    return client.post("/v1/swap", json={"inputs": [proof], "outputs": [output]})


def test_disabled_and_operator(tmp_path):
    config = settings(tmp_path)
    for surface, mode in (("public", "off"), ("operator", "on")):
        app = create_app(replace(config, token_refresh=mode), surface=surface)
        with TestClient(app) as client:
            assert client.post(refresh.PATH).status_code == 404
            assert refresh.PATH not in client.get("/openapi.json").json()["paths"]
            if surface == "public":
                assert "clear_token_refresh" not in client.get("/v1/info").json()
    with sqlite3.connect(config.database_path) as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='refresh_receipts'"
        ).fetchone()


def contract(config):
    app = create_app(config)
    key = app.state.keyset
    retry = secrets.token_hex(32)
    with TestClient(app) as client:
        first = issue_proof(client, key)
        second = issue_proof(client, key, amount=1, secret="second")
        token = encode(key, first, second)
        before = client.get("/v1/info").json()
        assert before["clear_token_refresh"]["mode"] == "on"
        supply = app.state.store.metrics(key.id)["cmus"][0]["supply"]
        original = post(client, token, retry)
        assert app.state.store.metrics(key.id)["cmus"][0]["supply"] == supply
        assert original.status_code == 200
        result = original.json()
        fresh = result.pop("token")
        assert fresh != token
        assert result == dict(
            mint=config.mint_url, unit=key.unit, keyset_id=key.id, amount=9
        )
        notes = decode_token_v4(fresh)["token"][0]["proofs"]
        assert sum(p["amount"] for p in notes) == 9
        with app.state.store._connection() as db:
            table = refresh.table_name(app.state.store)
            row = db.execute(f"SELECT * FROM {table}").fetchone()
            for value in (retry, token, fresh, first["secret"], notes[0]["secret"]):
                assert value not in str(dict(row))
    with TestClient(create_app(config, surface="public")) as client:
        assert post(client, token, retry).content == original.content
        assert post(client, fresh, retry).status_code == 409
        assert post(client, token).status_code == 400
        assert swap(client, key, first).status_code == 400
        with app.state.store._connection() as db:
            assert (
                db.execute(
                    "SELECT COUNT(*) AS n FROM audit_log WHERE action='swap'"
                ).fetchone()["n"]
                == 1
            )
        for note in notes:
            assert swap(client, key, note).status_code == 200
        assert post(client, fresh).status_code == 400
        assert post(client, token, retry).content == original.content


def test_contract(tmp_path):
    contract(replace(settings(tmp_path), token_refresh="on"))


def test_postgres(ready, target):
    install_refresh(target[0], "mint")
    contract(replace(ready, token_refresh="on"))


def test_untrusted_inputs(tmp_path):
    app = create_app(replace(settings(tmp_path), token_refresh="on"))
    key = app.state.keyset
    with TestClient(app) as client:
        proof = issue_proof(client, key)
        valid = encode(key, proof)
        assert client.post(refresh.PATH, json={"token": valid}).status_code == 400
        headers = {"Idempotency-Key": secrets.token_hex(32)}
        assert (
            client.post(
                refresh.PATH, headers=headers, json={"token": "a" * 65536}
            ).status_code
            == 413
        )
        duplicate = client.post(
            refresh.PATH,
            headers={**headers, "Content-Type": "application/json"},
            content='{"token":"cashuBinvalid","token":"' + valid + '"}',
        )
        assert duplicate.status_code == 400
        conditional = issue_proof(client, key, secret=' ["P2PK",{}]')
        for bad in (
            "cashuAxxxx",
            "cashuB!!!",
            encode(key, conditional),
            encode(key, proof, mint="https://other.example"),
            encode(key, proof, unit="sat"),
            encode(key, proof, proof),
            encode(key, dict(proof, amount=4)),
            encode(key, dict(proof, witness="unsupported")),
            encode(key, dict(proof, id="01" + "00" * 32)),
            encode(key, dict(proof, C="00" * 33)),
            encode(key, *([proof] * 129)),
        ):
            resp = post(client, bad)
            assert resp.status_code == 400
            assert bad not in resp.text and proof["secret"] not in resp.text
        assert swap(client, key, proof).status_code == 200


def test_independent_cmu_and_short_id(tmp_path):
    app = create_app(replace(settings(tmp_path), token_refresh="on"))
    headers = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    npub = "npub1treasurer0000000000000000000000000000000000000000"
    with TestClient(app) as client:
        client.post("/v1/operator/treasurers", json={"npub": npub}, headers=headers)
        grant = client.post(
            "/v1/operator/treasurer-grants", json={"npub": npub}, headers=headers
        ).json()
        cmu = client.post(
            "/v1/operator/cmus",
            headers=headers,
            json={"grant_id": grant["id"], "name": "Another CMU"},
        ).json()
        key = app.state.store.keysets[cmu["keyset_id"]]
        other = issue_proof(client, key, secret="independent")
        root = issue_proof(client, app.state.keyset)
        assert post(client, encode(key, other, root)).status_code == 400
        assert post(client, encode(app.state.keyset, other)).status_code == 400
        raw = cbor2.loads(base64.urlsafe_b64decode(encode(key, other)[6:] + "=="))
        raw["t"][0]["i"] = bytes.fromhex(key.id[:16])
        short = "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(raw)).decode()
        result = post(client, short).json()
        assert result["keyset_id"] == key.id and result["unit"] == key.unit
        assert swap(client, app.state.keyset, root).status_code == 200


def test_rollback_and_drain(tmp_path, monkeypatch):
    config = replace(settings(tmp_path), token_refresh="on")
    app = create_app(config)
    key = app.state.keyset
    retry = secrets.token_hex(32)
    with TestClient(app) as client:
        token = encode(key, issue_proof(client, key))
        with sqlite3.connect(config.database_path) as db:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON refresh_receipts
                BEGIN SELECT RAISE(ABORT, 'private test diagnostic'); END""")
            reply = post(client, token, retry)
            assert reply.status_code == 503 and "private" not in reply.text
            assert not db.execute("SELECT 1 FROM spent_proofs").fetchone()
            assert not db.execute(
                "SELECT 1 FROM audit_log WHERE action='swap'"
            ).fetchone()
            assert db.execute("SELECT COUNT(*) FROM signed_outputs").fetchone()[0] == 1
            db.execute("DROP TRIGGER fail")
        result = post(client, token, retry)
        assert result.status_code == 200
        monkeypatch.setattr(refresh, "CAPACITY", 1)
        assert post(client, result.json()["token"]).status_code == 429
        assert post(client, token, retry).content == result.content
    with TestClient(create_app(replace(config, token_refresh="drain"))) as client:
        assert post(client, token, retry).content == result.content
        assert post(client, result.json()["token"]).status_code == 409
        with sqlite3.connect(config.database_path) as db:
            db.execute("UPDATE refresh_receipts SET expires=0")
        assert post(client, token, retry).status_code == 409


def race(config, mode):
    app = create_app(config)
    key = app.state.keyset
    with TestClient(app) as a, TestClient(create_app(config)) as b:
        proof = issue_proof(a, key)
        token = encode(key, proof)
        retry = secrets.token_hex(32)
        barrier = Barrier(2)

        def run(client):
            barrier.wait(timeout=5)
            if client is b:
                if mode == "swap":
                    return swap(client, key, proof)
                if mode == "different":
                    return post(client, token)
            return post(client, token, retry)

        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(run, [a, b]))
        if mode == "same":
            assert all(r.status_code == 200 for r in replies)
            assert replies[0].content == replies[1].content
        else:
            assert sorted(r.status_code for r in replies) == [200, 400]


@pytest.mark.parametrize("mode", ["same", "different", "swap"])
def test_race(tmp_path, mode):
    race(replace(settings(tmp_path), token_refresh="on"), mode)


@pytest.mark.parametrize("mode", ["same", "different", "swap"])
def test_postgres_race(ready, target, mode):
    install_refresh(target[0], "mint")
    race(replace(ready, token_refresh="on"), mode)


def test_refresh_backup_and_migration(tmp_path, target):
    from test_migration import run_transfer

    from clear.migration import MigrationError, snapshot
    from clear.postgres_admin import install

    config = replace(settings(tmp_path), token_refresh="on")
    retry = secrets.token_hex(32)
    with TestClient(create_app(config)) as client:
        key = client.app.state.keyset
        token = encode(key, issue_proof(client, key))
        original = post(client, token, retry)
        assert original.status_code == 200
    live = tmp_path / "with-receipts"
    assert snapshot(config.database_path, live)["rows"]["refresh_receipts"] == 1
    owner, runtime = target
    install(owner, "mint")
    with pytest.raises(MigrationError, match="drain"):
        run_transfer(live, owner, write=True)
    with TestClient(create_app(replace(config, database_path=live))) as client:
        assert post(client, token, retry).content == original.content
    with sqlite3.connect(config.database_path) as db:
        db.execute("UPDATE refresh_receipts SET expires=0")
    with TestClient(create_app(replace(config, token_refresh="drain"))):
        pass
    drained = tmp_path / "drained"
    assert snapshot(config.database_path, drained)["rows"]["refresh_receipts"] == 0
    run_transfer(drained, owner, write=True)
    run_transfer(drained, owner)
    install_refresh(owner, "mint")
    with TestClient(create_app(replace(runtime, token_refresh="on"))) as client:
        assert post(client, token, retry).status_code == 400
        assert post(client, original.json()["token"]).status_code == 200


def test_refresh_pg_backup(ready, target, restore_target, tmp_path):
    import subprocess

    owner, _ = target
    install_refresh(owner, "mint")
    retry = secrets.token_hex(32)
    with TestClient(create_app(replace(ready, token_refresh="on"))) as client:
        key = client.app.state.keyset
        token = encode(key, issue_proof(client, key))
        original = post(client, token, retry)
        assert original.status_code == 200
    archive = tmp_path / "refresh.dump"
    destination, config = restore_target
    subprocess.run(["pg_dump", "-Fc", "-f", archive, owner], check=True)
    subprocess.run(
        ["pg_restore", "--single-transaction", "-d", destination, archive], check=True
    )
    with TestClient(create_app(replace(config, token_refresh="on"))) as client:
        assert post(client, token, retry).content == original.content
        assert post(client, token).status_code == 400
        assert post(client, original.json()["token"]).status_code == 200


def test_receipt_corruption_fails_closed(tmp_path):
    config = replace(settings(tmp_path), token_refresh="on")
    retry = secrets.token_hex(32)
    with TestClient(create_app(config)) as client:
        key = client.app.state.keyset
        token = encode(key, issue_proof(client, key))
        result = post(client, token, retry)
        assert result.status_code == 200
        with sqlite3.connect(config.database_path) as db:
            db.execute("UPDATE refresh_receipts SET sealed='00'")
        reply = post(client, token, retry)
        assert reply.status_code == 503 and token not in reply.text
        assert post(client, token).status_code == 400
        assert post(client, result.json()["token"]).status_code == 200


def test_invalid_replacement_rolls_back(tmp_path, monkeypatch):
    config = replace(settings(tmp_path), token_refresh="on")
    with TestClient(create_app(config)) as client:
        key = client.app.state.keyset
        proof = issue_proof(client, key)
        monkeypatch.setattr(refresh, "unblind_signature", lambda *_: proof)
        assert post(client, encode(key, proof)).status_code == 400
        assert swap(client, key, proof).status_code == 200
