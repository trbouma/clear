"""Synthetic notes only. The two encodings share proofs and recovery identity."""

import hashlib
import io
import secrets
import sys
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_clear import issue_proof, settings
from test_consolidate import merge
from test_refresh import encode, post
from test_split import split
from test_tokens import NUT00_TOKEN, wire_payload, wire_token

from clear import cli, refresh, token_sharing
from clear.main import create_app
from clear.postgres_admin import install_refresh
from clear.tokens import (
    bech32m_to_cashub,
    cashub_to_bech32m,
    decode_token,
    decode_token_v4,
    encode_token_v4,
)


def test_acorn_interop():
    # Digest produced by Safebox-Acorn 3f31769 on the public NUT-00 vector.
    shared = cashub_to_bech32m(NUT00_TOKEN)
    assert hashlib.sha256(shared.encode()).hexdigest() == (
        "4f7a5e6bce8e3f3bda57fbd108f2c61517162cbbd0e7a7bac6ca01989bf77eec"
    )
    assert decode_token("cashu:" + shared.upper()) == decode_token(NUT00_TOKEN)
    assert bech32m_to_cashub(shared) == NUT00_TOKEN
    with pytest.raises(ValueError):
        decode_token_v4(shared, max_proofs=2)


@pytest.mark.parametrize("n", range(3))
def test_exact_round_trip(n):
    raw = wire_payload()
    raw["d"] = "é" + "x" * n
    proof = raw["t"][0]["p"][0]
    proof["d"] = {k: bytes(32) for k in ("e", "s", "r")}
    proof["w"] = "witness"
    padded = wire_token(raw)
    for token in (padded, padded.rstrip("=")):
        shared = cashub_to_bech32m("cashu:" + token)
        assert shared.startswith("cashub1") and shared.isalnum()
        assert bech32m_to_cashub("cashu:" + shared.upper()) == token
        decoded = decode_token_v4(shared)
        assert decoded == decode_token(token)
        args = dict(**decoded["token"][0], memo=raw["d"], unit=raw["u"])
        assert encode_token_v4(**args, token_format="bech32m") == cashub_to_bech32m(
            encode_token_v4(**args)
        )


def test_invalid_sharing():
    shared = cashub_to_bech32m(NUT00_TOKEN)
    for bad in (
        shared[:-1],
        shared[:10].upper() + shared[10:],
        shared + "!",
        "cashub1" + "q" * token_sharing.MAX_SHARED,
        "creqb1" + shared[7:],
        token_sharing.wrap("cashuBoA"),
    ):
        with pytest.raises(ValueError):
            decode_token(bad)
    for bad in ("cashuAinvalid", "cashuBoA===", "cashuBoB==", "cashuBoA"):
        with pytest.raises(ValueError):
            cashub_to_bech32m(bad)


def test_offline_cli(monkeypatch, capsys):
    original = NUT00_TOKEN
    for fmt in ("bech32m", "cashuB"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(original + "\n"))
        monkeypatch.setattr(sys, "argv", ["clear", "token-convert", "--to", fmt])
        cli.main()
        original = capsys.readouterr().out.strip()
    assert original == NUT00_TOKEN


def exchange_contract(config):
    config = replace(
        config, token_refresh="on", token_split="on", token_consolidate="on"
    )
    with TestClient(create_app(config)) as c:
        key = c.app.state.keyset
        original = encode(key, issue_proof(c, key))
        shared = cashub_to_bech32m(original)
        retry = secrets.token_hex(32)
        headers = {"Idempotency-Key": retry, "X-Clear-Token-Format": "bech32m"}
        assert post(c, shared[:-1], retry).status_code == 400
        assert (
            c.post(
                refresh.PATH,
                json={"token": shared},
                headers={**headers, "X-Clear-Token-Format": "bad"},
            ).status_code
            == 400
        )
        fresh = post(c, original, retry).json()["token"]
        assert fresh.startswith("cashuB")
        recovered = c.post(
            refresh.PATH, json={"token": shared.upper()}, headers=headers
        )
        assert bech32m_to_cashub(recovered.json()["token"]) == fresh
        assert post(c, shared).status_code == 400
        result = c.post(
            refresh.SPLIT_PATH,
            json={"token": cashub_to_bech32m(fresh), "amount": 1},
            headers=headers,
        ).json()
        replay = split(c, fresh, retry=retry).json()
        for name in ("payment", "change"):
            assert bech32m_to_cashub(result[name]["token"]) == replay[name]["token"]
        legs = [replay[k]["token"] for k in ("payment", "change")]
        assert merge(c, [legs[0], result["payment"]["token"]]).status_code == 400
        mixed = [legs[0], result["change"]["token"]]
        consolidated = c.post(
            refresh.CONSOLIDATE_PATH, json={"tokens": mixed}, headers=headers
        ).json()
        assert consolidated["amount"] == 8
        assert (
            bech32m_to_cashub(consolidated["token"])
            == merge(c, legs, retry).json()["token"]
        )
        assert merge(c, legs[::-1], retry).status_code == 409


def test_sharing_sqlite(tmp_path):
    exchange_contract(settings(tmp_path))


def test_sharing_postgres(ready, target):
    install_refresh(target[0], "mint")
    exchange_contract(ready)
