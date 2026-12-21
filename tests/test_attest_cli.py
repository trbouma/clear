"""Exercise the offline signer without any deployed operator credentials."""

import getpass
import json
import stat
import time
import warnings
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from stroma import Keys

from clear import attest_cli as cli
from clear.config import Settings
from clear.main import create_app
from clear.service_commissioning import (
    create_commissioning_request,
    verify_operator_attestation,
)


@pytest.fixture
def mint(tmp_path, monkeypatch):
    service, operator = Keys(), Keys()
    request = tmp_path / "request.json"
    output = tmp_path / "attestation.json"
    data = create_commissioning_request(
        service.private_key_bech32(), operator.public_key_bech32(), "independent"
    )
    request.write_text(json.dumps(data))
    monkeypatch.setattr(cli, "interactive_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "SIGN")
    monkeypatch.setattr(getpass, "getpass", lambda _: operator.private_key_bech32())
    args = [str(request), "--service-npub", service.public_key_bech32()]
    return SimpleNamespace(
        service=service,
        operator=operator,
        request=request,
        output=output,
        data=data,
        args=args,
        sign=["sign", *args, "--output", str(output)],
    )


def test_round_trip_with_real_api(mint, tmp_path, capsys, monkeypatch):
    settings = Settings(
        database_path=tmp_path / "clear.sqlite3",
        master_secret="11" * 32,
        operator_token="test-operator-token-that-is-long-enough",
        mint_service_nsec=mint.service.private_key_bech32(),
        mint_service_management="independent",
        root_api_loopback_only=False,
    )
    headers = {"Authorization": f"Bearer {settings.operator_token}"}
    with TestClient(create_app(settings)) as client:
        pending = client.post(
            "/v1/operator/service/request",
            headers=headers,
            json={"operator_npub": mint.operator.public_key_bech32()},
        )
        pending.raise_for_status()
        mint.request.write_text(pending.text)
        assert cli.main(["review", *mint.args]) == 0
        mint.request.write_text(client.get("/v1/service-identity").text)
        assert cli.main(["review", *mint.args]) == 0
        mint.request.write_text(pending.text)
        assert cli.main(mint.sign) == 0
        assert stat.S_IMODE(mint.output.stat().st_mode) == 0o600
        event = json.loads(mint.output.read_text())
        assert set(event) == {
            "id",
            "kind",
            "tags",
            "created_at",
            "pubkey",
            "content",
            "sig",
        }
        accepted = client.post(
            "/v1/operator/service/commission", headers=headers, json={"event": event}
        )
        accepted.raise_for_status()
        assert accepted.json()["state"] == "commissioned"
        check = client.post("/v1/operator/service/verify", headers=headers)
        assert check.json()["operator_npub"] == mint.operator.public_key_bech32()
    with TestClient(create_app(settings, surface="public")) as client:
        document = client.get("/v1/service-identity").json()
    future = int(time.time()) + 86401
    monkeypatch.setattr(time, "time", lambda: future)
    mint.request.write_text(json.dumps(document))
    assert cli.main(["verify", *mint.args]) == 0
    out, err = capsys.readouterr()
    assert mint.operator.public_key_bech32() in out
    for secret in (mint.operator.private_key_bech32(), mint.operator.private_key_hex()):
        assert secret not in out + err + mint.output.read_text()
    for name in document["evidence"]:
        damaged = json.loads(mint.request.read_text())
        damaged["evidence"][name]["content"] += " "
        mint.request.write_text(json.dumps(damaged))
        assert cli.main(["verify", *mint.args]) == 1
        mint.request.write_text(json.dumps(document))
    document["service_identity"]["operator"]["npub"] = Keys().public_key_bech32()
    mint.request.write_text(json.dumps(document))
    assert cli.main(["verify", *mint.args]) == 1


def test_raw_request_and_historical_evidence(mint, monkeypatch):
    assert cli.main(mint.sign) == 0
    signed = json.loads(mint.output.read_text())
    svc = mint.service.public_key_bech32()
    verify_operator_attestation(
        mint.data, signed, service_npub=svc, management="independent"
    )
    assert cli.main(mint.sign) == 1
    assert json.loads(mint.output.read_text()) == signed
    future = int(time.time()) + 86401
    monkeypatch.setattr(time, "time", lambda: future)
    assert cli.main(["review", *mint.args]) == 1


@pytest.mark.parametrize(
    "reason",
    [
        "expired",
        "tamper",
        "other-service",
        "managed",
        "cancel",
        "no-tty",
        "malformed",
        "exists",
    ],
)
def test_reject_before_prompting_for_key(mint, reason, monkeypatch):
    def forbidden(*args):
        pytest.fail("must not request key")

    monkeypatch.setattr(getpass, "getpass", forbidden)
    if reason in ("expired", "managed"):
        data = create_commissioning_request(
            mint.service.private_key_bech32(),
            mint.operator.public_key_bech32(),
            "independent" if reason == "expired" else "mainstay-managed",
            now=int(time.time()) - 86401 if reason == "expired" else None,
        )
        mint.request.write_text(json.dumps(data))
    elif reason == "tamper":
        mint.request.write_text(json.dumps(dict(mint.data, sig="00" * 64)))
    elif reason == "other-service":
        mint.sign[3] = Keys().public_key_bech32()
    elif reason == "cancel":
        monkeypatch.setattr("builtins.input", lambda _: "no")
    elif reason == "no-tty":
        monkeypatch.setattr(cli, "interactive_terminal", lambda: False)
    elif reason == "malformed":
        mint.request.write_text("bad")
    elif reason == "exists":
        mint.output.write_text("keep")
    assert cli.main(mint.sign) == 1
    if reason == "exists":
        assert mint.output.read_text() == "keep"
    else:
        assert not mint.output.exists()


@pytest.mark.parametrize("reason", ["wrong", "bad", "echo", "cancel"])
def test_no_secret_leak_or_output(mint, monkeypatch, capsys, reason):
    key = Keys().private_key_bech32() if reason == "wrong" else "nsec1invalid-test-data"

    def read(_):
        if reason == "echo":
            warnings.warn("unsafe prompt", getpass.GetPassWarning, stacklevel=2)
        if reason == "cancel":
            raise KeyboardInterrupt
        return key

    monkeypatch.setattr(getpass, "getpass", read)
    assert cli.main(mint.sign) == 1
    assert not mint.output.exists()
    out, err = capsys.readouterr()
    assert key not in out + err
