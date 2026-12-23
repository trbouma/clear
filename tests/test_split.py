"""Mint-assisted split contracts. All tokens and databases are disposable."""

import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from test_clear import OPERATOR_TOKEN, issue_proof, settings
from test_refresh import encode, post, swap

from clear import refresh
from clear.main import create_app
from clear.postgres_admin import install_refresh
from clear.tokens import decode_token_v4


def split(client, token, amount=1, retry=None):
    result = client.post(
        refresh.SPLIT_PATH,
        json={"token": token, "amount": amount},
        headers={"Idempotency-Key": retry or secrets.token_hex(32)},
    )
    assert result.headers["cache-control"] == "no-store"
    return result


def test_isolation(tmp_path):
    config = settings(tmp_path)
    with pytest.raises(ValueError, match="CLEAR_TOKEN_SPLIT"):
        replace(config, token_split="yes")
    for surface, mode in (("public", "off"), ("operator", "on")):
        with TestClient(
            create_app(replace(config, token_split=mode), surface=surface)
        ) as c:
            assert c.post(refresh.SPLIT_PATH).status_code == 404
            assert refresh.SPLIT_PATH not in c.get("/openapi.json").json()["paths"]
            assert "clear_token_split" not in c.get("/v1/info").json()
    with sqlite3.connect(config.database_path) as db:
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='refresh_receipts'"
        ).fetchone()
    with TestClient(create_app(replace(config, token_refresh="on"))) as c:
        assert c.post(refresh.SPLIT_PATH).status_code == 404
        assert "clear_token_split" not in c.get("/v1/info").json()


def contract(config):
    config = replace(config, token_split="on")
    retry = secrets.token_hex(32)
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        info = c.get("/v1/info").json()
        assert "clear_token_refresh" not in info
        assert c.post(refresh.PATH).status_code == 404
        assert info["clear_token_split"]["path"] == "/v1/token/split"
        assert info["clear_token_split"]["mode"] == "on"
        inputs = [issue_proof(c, key, n, f"input-{n}") for n in (64, 32, 16, 8, 2, 1)]
        token = encode(key, *inputs)
        store = c.app.state.store
        supply = store.metrics(key.id)["cmus"][0]["supply"]
        original = split(c, token, 1, retry)
        assert original.status_code == 200
        result = original.json()
        assert result["mint"] == config.mint_url
        assert result["keyset_id"] == key.id and result["unit"] == key.unit
        assert result["amount"] == 123
        assert store.metrics(key.id)["cmus"][0]["supply"] == supply
        assert split(c, token, 2, retry).status_code == 409
        assert split(c, result["change"]["token"], 1, retry).status_code == 409
        assert split(c, token).status_code == 400
        assert swap(c, key, inputs[0]).status_code == 400
        with store._connection() as db:
            row = db.execute(f"SELECT * FROM {refresh.table_name(store)}").fetchone()
            stored = str(dict(row))
            assert all(
                value not in stored
                for value in (
                    token,
                    retry,
                    result["payment"]["token"],
                    result["change"]["token"],
                )
            )
            assert (
                db.execute(
                    "SELECT COUNT(*) AS n FROM audit_log WHERE action='swap'"
                ).fetchone()["n"]
                == 1
            )

    with TestClient(create_app(config, surface="public")) as c:
        assert split(c, token, 1, retry).content == original.content
        seen = {p["secret"] for p in inputs}
        for name, value in (("payment", 1), ("change", 122)):
            leg = result[name]
            decoded = decode_token_v4(leg["token"])
            assert decoded["unit"] == key.unit
            (entry,) = decoded["token"]
            assert entry["mint"] == config.mint_url
            assert sum(p["amount"] for p in entry["proofs"]) == leg["amount"] == value
            for p in entry["proofs"]:
                assert p["id"] == key.id and p["secret"] not in seen
                seen.add(p["secret"])
                assert swap(c, key, p).status_code == 200
            assert split(c, token, 1, retry).content == original.content
        assert store.metrics(key.id)["cmus"][0]["supply"] == supply


def test_sqlite(tmp_path):
    contract(settings(tmp_path))


def test_postgres(ready, target):
    install_refresh(target[0], "mint")
    contract(ready)


def test_reject_before_spending(tmp_path):
    with TestClient(create_app(replace(settings(tmp_path), token_split="on"))) as c:
        key = c.app.state.keyset
        proof = issue_proof(c, key)
        token = encode(key, proof)
        for n in (0, -1, 8, 9, 2**64, True, 1.5, "1", None, [], {}):
            assert split(c, token, n).status_code == 400
        for bad in (
            "cashuB!",
            encode(key, proof, proof),
            encode(key, proof, unit="sat"),
            encode(key, proof, mint="https://wrong.example"),
            encode(key, dict(proof, amount=4)),
            encode(key, dict(proof, witness="no")),
            encode(key, issue_proof(c, key, secret='["P2PK",{}]')),
        ):
            response = split(c, bad)
            assert response.status_code == 400 and bad not in response.text
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": secrets.token_hex(32),
        }
        for fields in ("", ',"amount":1,"amount":2', ',"amount":1,"extra":1'):
            raw = '{"token":"' + token + '"' + fields + "}"
            assert (
                c.post(refresh.SPLIT_PATH, content=raw, headers=headers).status_code
                == 400
            )
        assert (
            c.post(refresh.SPLIT_PATH, json={"token": token, "amount": 1}).status_code
            == 400
        )
        assert (
            c.post(
                refresh.SPLIT_PATH, content=b"a" * 65537, headers=headers
            ).status_code
            == 413
        )
        assert swap(c, key, proof).status_code == 200


def test_independent_unit(tmp_path):
    headers = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    npub = "npub1treasurer0000000000000000000000000000000000000000"
    with TestClient(create_app(replace(settings(tmp_path), token_split="on"))) as c:
        c.post("/v1/operator/treasurers", json={"npub": npub}, headers=headers)
        grant = c.post(
            "/v1/operator/treasurer-grants", json={"npub": npub}, headers=headers
        ).json()
        cmu = c.post(
            "/v1/operator/cmus",
            headers=headers,
            json={"grant_id": grant["id"], "name": "Inference Credits"},
        ).json()
        key = c.app.state.store.keysets[cmu["keyset_id"]]
        root = c.app.state.keyset
        other = issue_proof(c, root)
        proof = issue_proof(c, key, 2, "another")
        assert split(c, encode(key, proof, other)).status_code == 400
        assert split(c, encode(root, proof)).status_code == 400
        result = split(c, encode(key, proof)).json()
        assert result["unit"] == key.unit and result["keyset_id"] == key.id
        assert result["payment"]["token"] != result["change"]["token"]
        for name in ("payment", "change"):
            (note,) = decode_token_v4(result[name]["token"])["token"][0]["proofs"]
            assert note["amount"] == 1 and swap(c, key, note).status_code == 200
        assert swap(c, root, other).status_code == 200


def test_recovery_and_limits(tmp_path, monkeypatch):
    config = replace(settings(tmp_path), token_split="on", token_refresh="on")
    retry = secrets.token_hex(32)
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        token = encode(key, issue_proof(c, key))
        with sqlite3.connect(config.database_path) as db:
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON refresh_receipts
                BEGIN SELECT RAISE(ABORT, 'internal'); END""")
            response = split(c, token, 3, retry)
            assert response.status_code == 503 and "internal" not in response.text
            assert not db.execute("SELECT 1 FROM spent_proofs").fetchone()
            assert db.execute("SELECT COUNT(*) FROM signed_outputs").fetchone()[0] == 1
            assert not db.execute(
                "SELECT 1 FROM audit_log WHERE action='swap'"
            ).fetchone()
            db.execute("DROP TRIGGER fail")
        monkeypatch.setattr(refresh, "CAPACITY", 1)
        original = split(c, token, 3, retry)
        assert original.status_code == 200
        change = original.json()["change"]["token"]
        assert split(c, change).status_code == 429
        assert post(c, token, retry).status_code == 400
        # Even accidental reuse of the same retry secret cannot cross the two routes.
        fresh = post(c, change, retry)
        assert fresh.status_code == 200
        assert split(c, token, 3, retry).content == original.content
        assert post(c, change, retry).content == fresh.content
    with TestClient(create_app(replace(config, token_split="drain"))) as c:
        assert c.get("/v1/info").json()["clear_token_split"]["mode"] == "drain"
        assert split(c, token, 3, retry).content == original.content
        assert split(c, fresh.json()["token"]).status_code == 409
        with sqlite3.connect(config.database_path) as db:
            db.execute(
                "UPDATE refresh_receipts SET expires=0 WHERE lookup LIKE 'split:%'"
            )
        assert split(c, token, 3, retry).status_code == 409
        assert post(c, change, retry).content == fresh.content


def race(config, mode):
    config = replace(config, token_refresh="on", token_split="on")
    with TestClient(create_app(config)) as a, TestClient(create_app(config)) as b:
        key = a.app.state.keyset
        proof = issue_proof(a, key)
        token = encode(key, proof)
        retry = secrets.token_hex(32)
        barrier = Barrier(2)

        def run(c):
            barrier.wait(timeout=5)
            if c is b:
                if mode == "swap":
                    return swap(c, key, proof)
                if mode == "refresh":
                    return post(c, token)
                if mode == "different":
                    return split(c, token)
            return split(c, token, 1, retry)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(run, [a, b]))
        if mode == "same":
            assert (
                results[0].status_code == 200
                and results[0].content == results[1].content
            )
        else:
            assert sorted(r.status_code for r in results) == [200, 400]


@pytest.mark.parametrize("mode", ["same", "different", "refresh", "swap"])
def test_race(tmp_path, mode):
    race(settings(tmp_path), mode)


@pytest.mark.parametrize("mode", ["same", "different", "refresh", "swap"])
def test_postgres_race(ready, target, mode):
    install_refresh(target[0], "mint")
    race(ready, mode)


def test_split_bounds_and_repeated_denominations(tmp_path, monkeypatch):
    config = replace(settings(tmp_path), token_split="on", max_order=2)
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        largest = max(key.public_keys)
        token = encode(key, *(issue_proof(c, key, largest, str(i)) for i in range(3)))
        with monkeypatch.context() as patch:
            patch.setattr(refresh, "MAX_OUTPUTS", 3)
            assert split(c, token, 1).status_code == 400
        with monkeypatch.context() as patch:
            patch.setattr(refresh, "MAX_SPLIT_AMOUNT", 2 * largest)
            assert split(c, token, 1).status_code == 400
        result = split(c, token, 1).json()
        notes = decode_token_v4(result["change"]["token"])["token"][0]["proofs"]
        assert sum(p["amount"] for p in notes) == 3 * largest - 1
        assert [p["amount"] for p in notes].count(largest) == 2


def test_invalid_leg_rolls_back(tmp_path, monkeypatch):
    with TestClient(create_app(replace(settings(tmp_path), token_split="on"))) as c:
        key = c.app.state.keyset
        proof = issue_proof(c, key, 2)
        token = encode(key, proof)
        with monkeypatch.context() as patch:
            patch.setattr(refresh, "unblind_signature", lambda *_: proof)
            assert split(c, token).status_code == 400
        assert swap(c, key, proof).status_code == 200


def test_refresh_receipt_compatibility(tmp_path):
    # A pre-split refresh receipt must still work after an upgrade.
    import hmac
    import json

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    config = replace(settings(tmp_path), token_refresh="on")
    secret = secrets.token_bytes(32)
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        token = encode(key, issue_proof(c, key))
        result = post(c, token, secret.hex())
        assert result.status_code == 200
        with sqlite3.connect(config.database_path) as db:
            lookup, binding, sealed = db.execute(
                "SELECT lookup,binding,sealed FROM refresh_receipts"
            ).fetchone()
        assert lookup == hmac.digest(secret, b"refresh-v1/lookup", "sha256").hex()
        aad = hmac.digest(secret, b"refresh-v1/token/" + token.encode(), "sha256")
        assert binding == aad.hex()
        cipher = AESGCM(hmac.digest(secret, b"refresh-v1/result", "sha256"))
        data = bytes.fromhex(sealed)
        assert json.loads(cipher.decrypt(data[:12], data[12:], aad)) == result.json()
    with TestClient(create_app(replace(config, token_split="on"))) as c:
        assert post(c, token, secret.hex()).content == result.content
        assert split(c, token, 1, secret.hex()).status_code == 400
        assert split(c, result.json()["token"]).status_code == 200
