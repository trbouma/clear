"""Mint-assisted consolidation with disposable notes and databases."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from test_clear import OPERATOR_TOKEN, issue_proof, settings
from test_refresh import encode, post, swap
from test_split import split

from clear import refresh
from clear.main import create_app
from clear.postgres_admin import install_refresh
from clear.tokens import decode_token_v4


def merge(c, tokens, retry=None):
    r = c.post(
        refresh.CONSOLIDATE_PATH,
        json={"tokens": tokens},
        headers={"Idempotency-Key": retry or secrets.token_hex(32)},
    )
    assert r.headers["cache-control"] == "no-store"
    return r


def test_disabled(tmp_path):
    config = settings(tmp_path)
    with pytest.raises(ValueError, match="CLEAR_TOKEN_CONSOLIDATE"):
        replace(config, token_consolidate="true")
    for surface, mode in (("public", "off"), ("operator", "on")):
        with TestClient(
            create_app(replace(config, token_consolidate=mode), surface=surface)
        ) as c:
            assert c.post(refresh.CONSOLIDATE_PATH).status_code == 404
            assert "clear_token_consolidate" not in c.get("/v1/info").json()


def contract(config):
    config = replace(config, token_consolidate="on")
    retry = secrets.token_hex(32)
    with TestClient(create_app(config)) as c:
        info = c.get("/v1/info").json()
        assert info["clear_token_consolidate"]["mode"] == "on"
        assert "clear_token_split" not in info and "clear_token_refresh" not in info
        key = c.app.state.keyset
        store = c.app.state.store
        notes = [issue_proof(c, key, n, str(i)) for i, n in enumerate([2, 1, 1])]
        tokens = [encode(key, *notes[:2]), encode(key, notes[2])]
        supply = store.metrics(key.id)["cmus"][0]["supply"]
        result = merge(c, tokens, retry)
        assert result.status_code == 200
        data = result.json()
        assert data["amount"] == 4 and data["mint"] == config.mint_url
        assert data["unit"] == key.unit and data["keyset_id"] == key.id
        (note,) = decode_token_v4(data["token"])["token"][0]["proofs"]
        assert note["amount"] == 4 and note["secret"] not in {
            n["secret"] for n in notes
        }
        assert merge(c, tokens[::-1], retry).status_code == 409
        assert merge(c, tokens).status_code == 400
        assert all(swap(c, key, n).status_code == 400 for n in notes)
        assert store.metrics(key.id)["cmus"][0]["supply"] == supply
        with store._connection() as db:
            row = db.execute(f"SELECT * FROM {refresh.table_name(store)}").fetchone()
            assert all(x not in str(dict(row)) for x in [*tokens, retry, data["token"]])
    with TestClient(
        create_app(replace(config, token_consolidate="drain"), surface="public")
    ) as c:
        assert merge(c, tokens, retry).content == result.content
        assert merge(c, tokens).status_code == 409
        assert swap(c, key, note).status_code == 200


def test_sqlite(tmp_path):
    contract(settings(tmp_path))


def test_postgres(ready, target):
    install_refresh(target[0], "mint")
    contract(ready)


def test_rejection_and_rollback(tmp_path, monkeypatch):
    with TestClient(
        create_app(replace(settings(tmp_path), token_consolidate="on"))
    ) as c:
        key = c.app.state.keyset
        a, b = [issue_proof(c, key, 1, s) for s in ("a", "b")]
        x, y = encode(key, a), encode(key, b)
        for bad in (
            None,
            x,
            [],
            [x],
            [x, False],
            [x, x],
            [x, encode(key, a, b)],
            [x, encode(key, b, unit="sat")],
            [x, encode(key, b, mint="https://other.example")],
            [x, encode(key, dict(b, amount=2))],
            [x, encode(key, dict(b, witness="no"))],
            [x, "cashuB!"],
            [x] * 33,
        ):
            r = merge(c, bad)
            assert r.status_code == 400 and x not in r.text
        assert (
            c.post(refresh.CONSOLIDATE_PATH, json={"tokens": [x, y]}).status_code == 400
        )
        with monkeypatch.context() as m:
            m.setattr(refresh, "MAX_PROOFS", 1)
            assert merge(c, [x, y]).status_code == 400
        with monkeypatch.context() as m:
            m.setattr(refresh, "unblind_signature", lambda *_: a)
            assert merge(c, [x, y]).status_code == 400
        assert swap(c, key, b).status_code == 200
        assert merge(c, [x, y]).status_code == 400
        assert swap(c, key, a).status_code == 200


def test_mixed_units(tmp_path):
    headers = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    npub = "npub1treasurer0000000000000000000000000000000000000000"
    with TestClient(
        create_app(replace(settings(tmp_path), token_consolidate="on"))
    ) as c:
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
        a, b = issue_proof(c, root), issue_proof(c, key, 2, "second")
        assert merge(c, [encode(root, a), encode(key, b)]).status_code == 400
        assert swap(c, root, a).status_code == swap(c, key, b).status_code == 200


def test_separate_capacity(tmp_path, monkeypatch):
    config = replace(
        settings(tmp_path), token_refresh="on", token_split="on", token_consolidate="on"
    )
    monkeypatch.setattr(refresh, "CAPACITY", 1)
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        retry = secrets.token_hex(32)
        tokens = [encode(key, issue_proof(c, key, 2, str(i))) for i in range(6)]
        assert merge(c, tokens[:2], retry).status_code == 200
        assert merge(c, tokens[2:4]).status_code == 429
        assert post(c, tokens[2], retry).status_code == 200
        assert split(c, tokens[3], 1, retry).status_code == 200


def race(config, same):
    config = replace(config, token_consolidate="on", token_refresh="on")
    with TestClient(create_app(config)) as a, TestClient(create_app(config)) as b:
        key = a.app.state.keyset
        tokens = [encode(key, issue_proof(a, key, 2, str(i))) for i in range(2)]
        retry = secrets.token_hex(32)
        barrier = Barrier(2)

        def run(c):
            barrier.wait(timeout=5)
            if c is b and not same:
                return post(c, tokens[0])
            return merge(c, tokens, retry)

        with ThreadPoolExecutor(2) as pool:
            x, y = pool.map(run, [a, b])
        if same:
            assert x.status_code == 200 and x.content == y.content
        else:
            assert sorted([x.status_code, y.status_code]) == [200, 400]


@pytest.mark.parametrize("same", [True, False])
def test_race(tmp_path, same):
    race(settings(tmp_path), same)


@pytest.mark.parametrize("same", [True, False])
def test_postgres_race(ready, target, same):
    install_refresh(target[0], "mint")
    race(ready, same)
