"""NUT-09 recovers committed signatures without issuing or spending value."""

import sqlite3

from fastapi.testclient import TestClient
from test_clear import (
    OPERATOR_TOKEN,
    blinded_output,
    issue_proof,
    settings,
    unblind,
)

from clear.main import create_app

RESTORE = "/v1/restore"
EMPTY = {"outputs": [], "signatures": []}


def snapshot(config):
    with sqlite3.connect(config.database_path) as db:
        return tuple(db.iterdump())


def test_restore_after_restart_preserves_order_and_accounting(tmp_path):
    config = settings(tmp_path)
    app = create_app(config)
    keyset = app.state.keyset
    first, r = blinded_output(keyset, 4, "one", 23)
    second, _ = blinded_output(keyset, 4, "two", 29)
    unknown, _ = blinded_output(keyset, 4, "other", 31)
    issued, _ = blinded_output(keyset, 8, "initial", 17)
    with TestClient(app) as client:
        proof = issue_proof(client, keyset, secret="initial")
        original = client.post(RESTORE, json={"outputs": [issued]}).json()
        assert original["outputs"] == [issued]
        assert unblind(keyset, 8, "initial", 17, original["signatures"][0]) == proof
        swap = {"inputs": [proof], "outputs": [first, second]}
        sent = client.post("/v1/swap", json=swap)
        assert sent.status_code == 200
        signatures = sent.json()["signatures"]

    with TestClient(create_app(config, surface="public")) as client:
        assert client.get("/v1/info").json()["nuts"]["9"] == {"supported": True}
        before = snapshot(config)
        request = {"outputs": [second, unknown, first]}
        for _ in range(2):
            reply = client.post(RESTORE, json=request)
            assert reply.status_code == 200
            assert reply.headers["cache-control"] == "no-store"
            assert reply.json() == {
                "outputs": [second, first],
                "signatures": signatures[::-1],
            }
        assert client.post(RESTORE, json={"outputs": [issued]}).json() == original
        assert snapshot(config) == before
        assert client.post("/v1/swap", json=swap).status_code == 400
        recovered = unblind(keyset, 4, "one", r, reply.json()["signatures"][1])
        spend = {"inputs": [recovered], "outputs": [unknown]}
        assert client.post("/v1/swap", json=spend).status_code == 200
        assert client.post("/v1/swap", json=spend).status_code == 400

    with TestClient(create_app(config, surface="operator")) as operator:
        assert operator.post(RESTORE, json=request).status_code == 404


def test_restore_never_crosses_cmu_or_trusts_amount(tmp_path):
    app = create_app(settings(tmp_path))
    headers = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    npub = "npub1treasurer0000000000000000000000000000000000000000"
    with TestClient(app) as client:
        client.post("/v1/operator/treasurers", json={"npub": npub}, headers=headers)
        grant = client.post(
            "/v1/operator/treasurer-grants", json={"npub": npub}, headers=headers
        ).json()
        created = client.post(
            "/v1/operator/cmus",
            json={"grant_id": grant["id"], "name": "Independent Credits"},
            headers=headers,
        ).json()
        other = app.state.store.keysets[created["keyset_id"]]
        issue_proof(client, other, secret="independent")
        output, _ = blinded_output(other, 8, "independent", 17)
        wrong_keyset = dict(output, id=app.state.keyset.id)
        wrong_amount = dict(output, amount=4)
        assert client.post(
            RESTORE, json={"outputs": [wrong_keyset, wrong_amount]}
        ).json() == EMPTY
        result = client.post(RESTORE, json={"outputs": [dict(output, amount=0)]})
        assert result.json()["outputs"] == [output]
        signature, = result.json()["signatures"]
        assert signature["amount"] == 8 and signature["id"] == other.id


def test_restore_bounds_and_unknown_outputs(tmp_path):
    config = settings(tmp_path)
    app = create_app(config)
    output, _ = blinded_output(app.state.keyset, 4, "never signed", 21)
    with TestClient(app) as client:
        before = snapshot(config)
        assert client.post(RESTORE, json={"outputs": [output]}).json() == EMPTY
        for batch in (
            [],
            [output] * 257,
            [dict(output, B_="broken")],
            [dict(output, amount=-1)],
            [dict(output, amount=True)],
        ):
            assert client.post(RESTORE, json={"outputs": batch}).status_code == 422
        assert snapshot(config) == before
