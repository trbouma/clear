"""Offline operator attestation for independently managed Clear mints."""

import argparse
import getpass
import json
import os
import sys
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path

from stroma import Event, Keys

from clear.service_commissioning import (
    ADDRESSABLE_APPLICATION_EVENT_KIND,
    ATTESTATION_SCHEMA,
    SERVICE_TYPE,
    canonical_json,
    normalize_public_key,
    verify_commissioning_request,
    verify_operator_attestation,
    verify_service_descriptor,
)

MANAGEMENT = "independent"


class AttestationError(Exception):
    """Only fixed, non-sensitive diagnostics may be displayed."""


def read_document(path: Path) -> dict:
    with path.open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise AttestationError("Expected a commissioning document of at most 64 KiB.")
    document = json.loads(data)
    if not isinstance(document, dict):
        raise AttestationError("Expected a JSON object.")
    return document


def review(document: dict, service: str) -> tuple[dict, Event, str]:
    # Accept the CLI response, a public identity response or the event itself.
    source = document.get("evidence", document)
    if "evidence" in document or "service_identity" in document:
        identity = document["service_identity"]
        if identity["state"] != "commissioning-pending" or identity["npub"] != service:
            raise AttestationError("Expected a pending request from this service.")
    raw = source.get("commissioning_request", source)
    request, data = verify_commissioning_request(
        raw, service_npub=service, management=MANAGEMENT
    )
    operator, npub = normalize_public_key(data["requested_operator"], label="operator")
    expires = datetime.fromtimestamp(data["expires_at"], UTC)
    print(f"Independent Clear mint: {service}")
    print(f"Requested operator: {npub}")
    print(f"Request: {request.id}")
    print(f"Expires: {expires.isoformat()}")
    print("Signing publicly attests that this operator runs this mint service.")
    return raw, request, operator


def interactive_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def read_operator() -> Keys:
    if not interactive_terminal():
        raise AttestationError("Sign in an interactive terminal.")
    if input("Check both identities. Type SIGN to continue: ") != "SIGN":
        raise AttestationError("Cancelled.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        secret = getpass.getpass("Operator nsec (hidden): ").strip()
    if not secret.startswith("nsec1"):
        raise AttestationError("Expected an operator nsec.")
    return Keys(priv_k=secret)


def sign(raw: dict, request: Event, operator: str, service: str, output: Path) -> None:
    if output.exists() or output.is_symlink():
        raise AttestationError("Output already exists. Choose a new file.")
    keys = read_operator()
    if keys.public_key_hex() != operator:
        raise AttestationError("Key does not match the requested operator.")
    # The confirmation prompt may have remained open beyond the request lifetime.
    stamp = max(int(time.time()), request.created_at)
    if stamp >= json.loads(request.content)["expires_at"]:
        raise AttestationError("Request expired during confirmation.")
    mint = request.pub_key
    content = {
        "action": "authorize",
        "commissioning_request": request.id,
        "installation": operator,
        "issued_at": stamp,
        "management": MANAGEMENT,
        "previous": None,
        "relationship": "operates",
        "schema": ATTESTATION_SCHEMA,
        "schema_version": 1,
        "sequence": 1,
        "service": {"pubkey": mint, "type": SERVICE_TYPE},
    }
    event = Event(
        kind=ADDRESSABLE_APPLICATION_EVENT_KIND,
        content=canonical_json(content),
        tags=[
            ["d", f"{ATTESTATION_SCHEMA}:{mint}"],
            ["p", mint, "", "service"],
            ["e", request.id, "", "commissioning-request"],
            ["t", "mainstay-service-operator"],
            ["service-type", SERVICE_TYPE],
        ],
        created_at=stamp,
    )
    event.sign(keys)
    result = event.data()
    verify_operator_attestation(
        raw, result, service_npub=service, management=MANAGEMENT
    )
    with os.fdopen(
        os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
        "w",
        encoding="utf-8",
    ) as stream:
        stream.write(canonical_json(result) + "\n")
    print(f"Signed and verified locally. Event: {event.id}")
    print("No submission or publication was performed.")


def verify(document: dict, service: str) -> None:
    evidence = document["evidence"]
    attestation = evidence["operator_attestation"]
    # Historical evidence is valid after the request window has closed.
    verified = verify_operator_attestation(
        evidence["commissioning_request"],
        attestation,
        service_npub=service,
        management=MANAGEMENT,
        require_current_request=False,
    )
    descriptor = verify_service_descriptor(
        evidence["service_descriptor"],
        attestation,
        service_npub=service,
        management=MANAGEMENT,
    )
    identity = document["service_identity"]
    if (
        identity["state"] != "commissioned"
        or identity["npub"] != service
        or identity["management"] != MANAGEMENT
        or identity["type"] != SERVICE_TYPE
        or identity["descriptor_event_id"] != descriptor.id
        or identity["operator"]["npub"] != verified.operator_npub
        or identity["operator"]["attestation_event_id"] != verified.attestation.id
        or identity["operator"]["status"] != "verified"
    ):
        raise AttestationError("Service identity summary conflicts with the evidence.")
    print(f"Verified evidence for independent Clear mint: {service}")
    print(f"Operator: {verified.operator_npub}")
    print(f"Attestation: {verified.attestation.id}")
    print(f"Descriptor: {descriptor.id}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("review", "Review a current mint-signed request without a private key"),
        ("sign", "Sign a request locally using a hidden terminal prompt"),
        ("verify", "Verify a saved /v1/service-identity response offline"),
    ):
        command = commands.add_parser(name, help=help_text, allow_abbrev=False)
        command.add_argument("file", type=Path, help="Local JSON document")
        command.add_argument(
            "--service-npub",
            required=True,
            help="Expected mint npub from a trusted source",
        )
        if name == "sign":
            command.add_argument(
                "--output",
                type=Path,
                required=True,
                help="New file for the signed public event",
            )
    args = parser.parse_args(argv)
    try:
        _, service = normalize_public_key(args.service_npub, label="service")
        if service != args.service_npub:
            raise AttestationError("Use the expected service npub.")
        document = read_document(args.file)
        if args.command == "verify":
            verify(document, service)
        else:
            raw, request, operator = review(document, service)
            if args.command == "sign":
                sign(raw, request, operator, service, args.output)
        return 0
    except AttestationError as exc:
        print(str(exc), file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("Cancelled.", file=sys.stderr)
    except Exception:
        # JSON, key and signer exceptions may contain private input.
        print(
            "Check the file, signatures, service identity, expiry and terminal.",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
