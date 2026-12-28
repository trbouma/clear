"""Disposable credit and relay contracts for the optional payment receiver."""

import asyncio
import base64
import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Thread

import cbor2
import pytest
from fastapi.testclient import TestClient
from stroma import BasicKeySigner, Entities, Event, GiftWrap, Keys
from test_clear import OPERATOR_TOKEN, issue_proof, settings
from test_refresh import swap

from clear import payments
from clear.main import create_app
from clear.payments import CLAIM, QUOTE
from clear.postgres_admin import install_payments
from clear.tokens import bech32m_to_cashub, decode_token_v4


@pytest.fixture(autouse=True)
def offline(monkeypatch):

    async def pause(self):
        await asyncio.Event().wait()

    run = payments.Payments.run
    monkeypatch.setattr(payments.Payments, "run", pause)
    return run


def enabled(config):
    return replace(
        config,
        payment_requests="on",
        payment_relay="wss://relay.example",
        payment_nsec=Keys().private_key_bech32(),
    )


def params(c, amount=8):
    key = c.app.state.keyset
    secret = secrets.token_hex(32)
    data = dict(
        amount=amount,
        unit=key.unit,
        keyset_id=key.id,
        claim_hash=hashlib.sha256(bytes.fromhex(secret)).hexdigest(),
    )
    return (
        data,
        {"Idempotency-Key": secrets.token_hex(32)},
        {"Authorization": "Bearer " + secret},
    )


def create(c, args):
    data, headers, _ = args
    r = c.post(QUOTE, json=data, headers=headers)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()


def claim(c, ref, auth):
    r = c.post(CLAIM, json={"quote": ref}, headers=auth)
    assert r.headers["cache-control"] == "no-store"
    return r


def status(c, ref, auth):
    return c.get(QUOTE + "/" + ref, headers=auth).json()["status"]


def payload(c, ref, *proofs):
    return dict(
        id=ref,
        unit=c.app.state.keyset.unit,
        mint=c.app.state.settings.mint_url,
        proofs=list(proofs),
    )


def wrapped(p, data, kind=14, receiver=None):
    sender = Keys()
    inner = Event(
        kind=kind,
        content=json.dumps(data),
        pub_key=sender.public_key_hex(),
        tags=[["p", receiver or p.receiver]],
    )
    return asyncio.run(GiftWrap(BasicKeySigner(sender)).wrap(inner, p.receiver))[0]


def collect(p, events):
    async def query(filters):
        assert filters["#p"] == [p.receiver] and filters["kinds"] == [1059]
        return events

    class Relay:
        pass

    relay = Relay()
    relay.query = query
    p.relay = relay
    asyncio.run(p.poll())


def test_isolation(tmp_path):
    cfg = settings(tmp_path)
    for mode in ("on", "drain", "yes"):
        with pytest.raises(ValueError):
            replace(cfg, payment_requests=mode)
    with pytest.raises(ValueError):
        replace(
            enabled(cfg),
            payment_nsec=Keys(priv_k=cfg.mint_service_nsec).private_key_bech32(),
        )
    for surface, config in [
        ("public", cfg),
        ("operator", enabled(cfg)),
        ("all", replace(cfg, token_refresh="on")),
    ]:
        with TestClient(create_app(config, surface=surface)) as c:
            assert c.post(QUOTE).status_code == c.post(CLAIM).status_code == 404
            assert "clear_payment_requests" not in c.get("/v1/info").json()
            assert QUOTE not in c.get("/openapi.json").json()["paths"]


def contract(config):
    cfg = enabled(config)
    with TestClient(create_app(cfg)) as c:
        p = c.app.state.payments
        key = c.app.state.keyset
        assert c.get("/v1/info").json()["clear_payment_requests"]["mode"] == "on"
        args = params(c)
        data, headers, auth = args
        q = create(c, args)
        ref = q["quote"]
        assert q == create(c, args)
        assert q["status"] == "UNPAID"
        assert q["request"].startswith("creqA")
        qr = cbor2.loads(base64.urlsafe_b64decode(q["request"][5:]))
        assert qr["m"] == [cfg.mint_url] and qr["u"] == key.unit
        assert qr["i"] == ref and qr["s"] and qr["a"] == 8
        assert Entities.decode(qr["t"][0]["a"]) == dict(
            pubkey=p.receiver, relay=cfg.payment_relay
        )
        assert auth["Authorization"][7:] not in str(qr)
        assert (
            c.post(QUOTE, json=dict(data, amount=2), headers=headers).status_code == 409
        )
        assert claim(c, ref, auth).status_code == 409
        fake = params(c)[2]
        assert c.get(QUOTE + "/" + ref, headers=fake).status_code == 404
        assert claim(c, ref, fake).status_code == 404
        note = issue_proof(c, key)
        supply = p.store.summary_for_keyset(key.id)
        msg = payload(c, ref, note)
        ev = wrapped(p, msg)
        collect(
            p,
            [
                wrapped(p, msg, kind=1),
                wrapped(p, msg, receiver=Keys().public_key_hex()),
            ],
        )
        assert status(c, ref, auth) == "UNPAID"
        collect(p, [ev, ev])
        assert status(c, ref, auth) == "PAID"
        assert "token" not in c.get(QUOTE + "/" + ref, headers=auth).json()
        assert "request" not in create(c, args)
        assert p.store.summary_for_keyset(key.id) == supply
        assert swap(c, key, note).status_code == 400
        assert claim(c, ref, fake).status_code == 404
        with p.store._connection() as db:
            saved = str(dict(p.lookup(db, ref)))
        assert note["secret"] not in saved and auth["Authorization"][7:] not in saved
        assert headers["Idempotency-Key"] not in saved
    with TestClient(
        create_app(replace(cfg, payment_requests="drain"), surface="public")
    ) as c:
        assert status(c, ref, auth) == "PAID"
        assert create(c, args)["status"] == "PAID"
        assert c.post(QUOTE, json=data, headers=params(c)[1]).status_code == 409
        invalid = {**auth, "X-Clear-Token-Format": "invalid"}
        assert claim(c, ref, invalid).status_code == 400
        assert status(c, ref, auth) == "PAID"
        shared = claim(c, ref, {**auth, "X-Clear-Token-Format": "bech32m"})
        assert shared.status_code == 200
        r = claim(c, ref, auth)
        assert r.status_code == 200 and r.json()["amount"] == 8
        assert bech32m_to_cashub(shared.json()["token"]) == r.json()["token"]
        assert r.json()["token"] not in saved
        assert status(c, ref, auth) == "CLAIMED"
        (new,) = decode_token_v4(r.json()["token"])["token"][0]["proofs"]
        assert new["secret"] != note["secret"] and new["amount"] == 8
        assert swap(c, key, new).status_code == 200
        assert claim(c, ref, auth).content == r.content


def test_sqlite(tmp_path):
    contract(settings(tmp_path))


def test_postgres(ready, target):
    install_payments(target[0], "mint")
    contract(ready)


def test_invalid(tmp_path, monkeypatch):
    with TestClient(create_app(enabled(settings(tmp_path)))) as c:
        args = params(c)
        data, headers, auth = args
        for bad in [dict(data, amount=i) for i in [True, 0, -1, 1.5, 2**31]] + [
            dict(data, keyset_id="00" * 33),
            dict(data, unit="sat"),
            dict(data, claim_hash="bad"),
            dict(data, extra=True),
        ]:
            assert c.post(QUOTE, json=bad, headers=headers).status_code == 400
        assert c.post(QUOTE, json=data).status_code == 400
        assert (
            c.post(
                QUOTE, json=dict(data, extra="*" * 2048), headers=headers
            ).status_code
            == 413
        )
        p = c.app.state.payments
        key = c.app.state.keyset
        ref = create(c, args)["quote"]
        a = issue_proof(c, key, 4, "a")
        b = issue_proof(c, key, 4, "b")
        msg = payload(c, ref, a, b)
        invalid = [
            dict(msg, mint="https://other.example"),
            dict(msg, unit="sat"),
            dict(msg, id="ab" * 16),
            dict(msg, proofs=[a]),
            dict(msg, proofs=[a, a]),
            dict(msg, proofs=[a, b, b]),
            dict(msg, proofs=[a, dict(b, witness="bad")]),
            dict(msg, proofs=[a, dict(b, id="00" * 33)]),
            dict(msg, proofs=[a, dict(b, secret="wrong")]),
        ]
        collect(p, [wrapped(p, m) for m in invalid])
        assert status(c, ref, auth) == "UNPAID"
        assert swap(c, key, b).status_code == 200
        collect(p, [wrapped(p, msg)])
        assert status(c, ref, auth) == "UNPAID"
        monkeypatch.setattr(p.store, "_now", lambda: 10**10)
        assert status(c, ref, auth) == "EXPIRED"
        assert claim(c, ref, auth).status_code == 409
        assert swap(c, key, a).status_code == 200


def test_restart_after_swap_failure(tmp_path, monkeypatch):
    cfg = enabled(settings(tmp_path))
    with TestClient(create_app(cfg)) as c:
        p = c.app.state.payments
        args = params(c)
        ref = create(c, args)["quote"]
        key = c.app.state.keyset
        note = issue_proof(c, key)
        real = p.crypt

        def fail(row, purpose, plaintext=None):
            if purpose == "result":
                raise RuntimeError
            return real(row, purpose, plaintext)

        monkeypatch.setattr(p, "crypt", fail)
        collect(p, [wrapped(p, payload(c, ref, note))])
        assert status(c, ref, args[2]) == "DETECTED"
        assert claim(c, ref, args[2]).status_code == 409
    with TestClient(create_app(cfg)) as c:
        p = c.app.state.payments
        collect(p, [])
        assert status(c, ref, args[2]) == "PAID"
        monkeypatch.setattr(p.store, "_now", lambda: 10**10)
        assert claim(c, ref, args[2]).status_code == 200


def race(config):
    cfg = enabled(config)
    with TestClient(create_app(cfg)) as a, TestClient(create_app(cfg)) as b:
        args = params(a)
        ref = create(a, args)["quote"]
        key = a.app.state.keyset
        notes = [issue_proof(a, key, 8, str(i)) for i in range(2)]
        barrier = Barrier(2)

        def run(i):
            c = (a, b)[i]
            barrier.wait(timeout=5)
            c.app.state.payments.detect(
                payload(c, ref, notes[i]), secrets.token_hex(32)
            )

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(run, [0, 1]))
            replies = list(pool.map(lambda c: claim(c, ref, args[2]), [a, b]))
        assert (
            replies[0].status_code == 200 and replies[0].content == replies[1].content
        )
        assert sorted(swap(a, key, n).status_code for n in notes) == [200, 400]


def test_race(tmp_path):
    race(settings(tmp_path))


def test_postgres_race(ready, target):
    install_payments(target[0], "mint")
    race(ready)


def test_local_relay(tmp_path, monkeypatch, offline):
    """Exercise the background loop, NIP-42 challenge and wire frames locally."""
    from websockets.sync.server import serve

    events = []

    def handler(ws):
        ws.send(json.dumps(["AUTH", "local-test"]))
        initial = json.loads(ws.recv(timeout=3))
        assert initial[0] == "REQ"
        kind, proof = json.loads(ws.recv(timeout=3))
        assert kind == "AUTH" and proof["kind"] == 22242
        assert Event.load(proof, validate=True).pub_key == initial[2]["#p"][0]
        ws.send(json.dumps(["OK", proof["id"], True, ""]))
        assert json.loads(ws.recv(timeout=3))[0] == "CLOSE"
        _, sub, filters = json.loads(ws.recv(timeout=3))
        for e in events:
            assert filters["since"] <= e.created_at <= filters["until"]
            ws.send(json.dumps(["EVENT", sub, e.data()]))
        ws.send(json.dumps(["EOSE", sub]))
        assert json.loads(ws.recv(timeout=3)) == ["CLOSE", sub]

    monkeypatch.setattr(payments.Payments, "run", offline)
    monkeypatch.setattr(payments, "POLL_SECONDS", 0.05)
    with serve(handler, "127.0.0.1", 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cfg = enabled(settings(tmp_path))
        app = create_app(cfg)
        p = app.state.payments
        # Keep production settings wss-only and use loopback for this fixture.
        p.relay.url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        with TestClient(app) as c:
            args = params(c)
            ref = create(c, args)["quote"]
            note = issue_proof(c, c.app.state.keyset)
            events.append(wrapped(p, payload(c, ref, note)))
            end = time.monotonic() + 5
            while time.monotonic() < end and status(c, ref, args[2]) != "PAID":
                time.sleep(0.05)
            assert claim(c, ref, args[2]).status_code == 200
        server.shutdown()
        thread.join(timeout=2)


def test_independent_credit(tmp_path):
    headers = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    npub = "npub1treasurer0000000000000000000000000000000000000000"
    with TestClient(create_app(enabled(settings(tmp_path)))) as c:
        c.post("/v1/operator/treasurers", json={"npub": npub}, headers=headers)
        grant = c.post(
            "/v1/operator/treasurer-grants", json={"npub": npub}, headers=headers
        ).json()
        cmu = c.post(
            "/v1/operator/cmus",
            headers=headers,
            json={"grant_id": grant["id"], "name": "Inference Credits"},
        ).json()
        p = c.app.state.payments
        key = p.store.keysets[cmu["keyset_id"]]
        root = c.app.state.keyset
        args = params(c)
        args[0].update(unit=key.unit, keyset_id=key.id)
        ref = create(c, args)["quote"]
        other = issue_proof(c, root, 8, "other")
        a, b = [issue_proof(c, key, 4, s) for s in ("one", "two")]
        supply = p.store.summary_for_keyset(key.id)
        collect(p, [wrapped(p, payload(c, ref, other))])
        assert status(c, ref, args[2]) == "UNPAID"
        assert swap(c, root, other).status_code == 200
        msg = dict(payload(c, ref, a, b), unit=key.unit)
        collect(p, [wrapped(p, msg)])
        result = claim(c, ref, args[2]).json()
        notes = decode_token_v4(result["token"])["token"][0]["proofs"]
        assert sum(n["amount"] for n in notes) == 8
        assert all(n["id"] == key.id for n in notes)
        assert p.store.summary_for_keyset(key.id) == supply


def test_deadline_and_capacity(tmp_path, monkeypatch):
    cfg = enabled(settings(tmp_path))
    with TestClient(create_app(cfg)) as c:
        p = c.app.state.payments
        args = params(c)
        monkeypatch.setattr(payments, "RATE", 1)
        q = create(c, args)
        ref = q["quote"]
        d, h, _ = params(c)
        assert c.post(QUOTE, json=d, headers=h).status_code == 429
        assert create(c, args) == q
        note = issue_proof(c, c.app.state.keyset)
        with monkeypatch.context() as m:
            m.setattr(p, "settle", lambda ref: None)
            collect(p, [wrapped(p, payload(c, ref, note))])
        assert status(c, ref, args[2]) == "DETECTED"
        monkeypatch.setattr(p.store, "_now", lambda: q["expires"])
        p.settle(ref)
        assert status(c, ref, args[2]) == "EXPIRED"
        assert swap(c, c.app.state.keyset, note).status_code == 200


def test_migration_preserves_requests(tmp_path, target):
    from test_migration import run_transfer

    from clear.migration import MigrationError, snapshot
    from clear.postgres_admin import install

    cfg = enabled(settings(tmp_path))
    with TestClient(create_app(cfg)) as c:
        create(c, params(c))
    path = tmp_path / "snapshot"
    assert snapshot(cfg.database_path, path)["rows"]["payment_requests"] == 1
    install(target[0], "mint")
    with pytest.raises(MigrationError, match="preserve payment requests"):
        run_transfer(path, target[0], write=True)
