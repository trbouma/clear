"""Optional, mint-assisted exchange of bearer tokens. Never log requests."""

import hmac
import json
import re
import secrets
from threading import BoundedSemaphore

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from clear import token_sharing
from clear.models import BlindedMessage, Proof
from clear.refresh_schema import SQLITE_INDEX, SQLITE_TABLE
from clear.store import ClearError
from clear.tokens import decode_token_v4, encode_token_v4
from clear.treasury import blind_output, split_amount, unblind_signature

PATH = "/v1/token/refresh"
SPLIT_PATH = "/v1/token/split"
CONSOLIDATE_PATH = "/v1/token/consolidate"
MAX_TOKENS = 32
MAX_SPLIT_AMOUNT = 2**31 - 1
MAX_OUTPUTS = 128
MAX_BODY = 65536
MAX_PROOFS = 128
WINDOW = 86400
CAPACITY = 10000
PER_MINUTE = 60


def discovery(settings):
    limits = {
        "fee": 0,
        "max_proofs": MAX_PROOFS,
        "max_body_bytes": MAX_BODY,
        "recovery_seconds": WINDOW,
    }
    extensions = {}
    if settings.token_refresh != "off":
        extensions["clear_token_refresh"] = {
            "path": PATH,
            "mode": settings.token_refresh,
            **limits,
        }
    if settings.token_split != "off":
        extensions["clear_token_split"] = {
            "path": SPLIT_PATH,
            "mode": settings.token_split,
            "max_input_amount": MAX_SPLIT_AMOUNT,
            "max_outputs": MAX_OUTPUTS,
            **limits,
        }
    if settings.token_consolidate != "off":
        extensions["clear_token_consolidate"] = {
            "path": CONSOLIDATE_PATH,
            "mode": settings.token_consolidate,
            "min_tokens": 2,
            "max_tokens": MAX_TOKENS,
            "max_input_amount": MAX_SPLIT_AMOUNT,
            "max_outputs": MAX_OUTPUTS,
            **limits,
        }
    return extensions


def table_name(store):
    return "clear_refresh.receipts" if store.postgres_url else "refresh_receipts"


def initialize(store):
    table = table_name(store)
    with store._transaction() as db:
        if store.postgres_url:
            if not db.execute("""
                SELECT 1 WHERE has_schema_privilege('clear_refresh', 'USAGE')
                AND has_table_privilege('clear_refresh.receipts', 'SELECT')
                AND has_table_privilege('clear_refresh.receipts', 'INSERT')
                AND has_table_privilege('clear_refresh.receipts', 'DELETE')
                AND NOT has_table_privilege('clear_refresh.receipts', 'UPDATE')
            """).fetchone():
                raise RuntimeError("check refresh receipt grants")
        else:
            db.execute(SQLITE_TABLE)
            db.execute(SQLITE_INDEX)
        db.execute(f"DELETE FROM {table} WHERE expires <= ?", (store._now(),))


def response(status, detail):
    return JSONResponse(
        {"detail": detail} if isinstance(detail, str) else detail,
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def requested_format(request):
    values = request.headers.getlist("x-clear-token-format")
    if not values:
        return "cashuB"
    if len(values) != 1 or values[0] not in ("cashuB", "bech32m"):
        raise ValueError("Unsupported token format")
    return values[0]


def token_response(result, token_format):
    # Only format the outgoing representation. All durable results remain V4.
    if token_format == "bech32m":
        legs = [result] if "token" in result else [result["payment"], result["change"]]
        for leg in legs:
            leg["token"] = token_sharing.wrap(leg["token"])
    return response(200, result)


def register(app, store, settings):
    if settings.token_refresh != "off":
        app.post(PATH, name="refresh_token")(handler(store, settings, split=False))
    if settings.token_split != "off":
        app.post(SPLIT_PATH, name="split_token")(handler(store, settings, split=True))
    if settings.token_consolidate != "off":
        app.post(CONSOLIDATE_PATH, name="consolidate_tokens")(
            handler(store, settings, consolidate=True)
        )


def handler(store, settings, *, split=False, consolidate=False):
    slots = BoundedSemaphore(4)

    async def handle(request: Request):
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or not re.fullmatch("[0-9a-f]{64}", keys[0]):
            return response(400, "A private 32-byte hexadecimal retry key is required")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return response(415, "Expected application/json")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                return response(413, "Request too large")
            body.extend(chunk)
        try:
            token_format = requested_format(request)
        except ValueError:
            return response(400, "Unsupported token format")
        try:
            payload = json.loads(body, object_pairs_hook=tuple)
            fields = {"token", "amount"} if split else {"token"}
            if consolidate:
                fields = {"tokens"}
            if not isinstance(payload, tuple) or len(payload) != len(fields):
                raise ValueError
            data = dict(payload)
            if data.keys() != fields:
                raise ValueError
            amount = data.get("amount")
            if split and (type(amount) is not int or not 0 < amount < MAX_SPLIT_AMOUNT):
                return response(
                    400, "Expected a positive integer payment within limits"
                )
            if consolidate:
                token = data["tokens"]
                if not isinstance(token, list) or not 2 <= len(token) <= MAX_TOKENS:
                    raise ValueError
            else:
                token = data["token"]
            for item in token if consolidate else [token]:
                if not isinstance(item, str) or not (
                    item.startswith("cashuB") or token_sharing.is_shared(item)
                ):
                    raise ValueError
                item.encode("ascii")
        except (ValueError, RecursionError):
            if consolidate:
                return response(400, f"Expected 2 to {MAX_TOKENS} V4 tokens")
            if split:
                return response(400, "Expected one V4 token and an integer amount")
            return response(400, "Expected one V4 token")
        if not slots.acquire(blocking=False):
            return response(503, "Busy. Retry the identical request")
        try:
            return await run_in_threadpool(
                exchange,
                store,
                settings,
                token,
                bytes.fromhex(keys[0]),
                amount,
                token_format,
            )
        except ClearError:
            return response(400, "Invalid, unsupported or spent Mint Notes")
        except Exception:
            # Neither framework validation nor database diagnostics may echo proofs.
            return response(503, "Outcome unknown. Retry the identical request")
        finally:
            slots.release()

    return handle


def exchange(store, settings, token, secret, amount=None, token_format="cashuB"):
    # Decode under the worker limit, before binding or taking a database lock.
    def original(value):
        return token_sharing.unwrap(value) if token_sharing.is_shared(value) else value

    try:
        token = (
            [original(t) for t in token] if isinstance(token, list) else original(token)
        )
    except ValueError:
        return response(400, "Invalid Bech32m token")

    # Separate one-way lookup, request binding and AEAD key. The ledger alone
    # cannot decrypt a receipt. The caller must save an independent random key.
    # Keep legacy receipt bindings unchanged. Bind every envelope in order.
    consolidate = isinstance(token, list)
    if consolidate:
        mode = settings.token_consolidate
        domain, prefix = b"consolidate-v1/", "consolidate:"
        request = json.dumps(token, separators=(",", ":")).encode()
    elif amount is not None:
        mode = settings.token_split
        domain, prefix = b"split-v1/", "split:"
        request = amount.to_bytes(4, "big") + token.encode()
    else:
        mode = settings.token_refresh
        domain, prefix = b"refresh-v1/", ""
        request = token.encode()
    lookup = prefix + hmac.digest(secret, domain + b"lookup", "sha256").hex()
    binding = hmac.digest(secret, domain + b"token/" + request, "sha256")
    cipher = AESGCM(hmac.digest(secret, domain + b"result", "sha256"))
    table = table_name(store)

    def recover(db, now):
        row = db.execute(
            f"SELECT binding, sealed, expires FROM {table} WHERE lookup = ?", (lookup,)
        ).fetchone()
        if row and row["expires"] > now:
            if not hmac.compare_digest(row["binding"], binding.hex()):
                return response(
                    409,
                    "Retry key already used with another request"
                    if prefix
                    else "Retry key already used with another token",
                )
            sealed = bytes.fromhex(row["sealed"])
            return token_response(
                json.loads(cipher.decrypt(sealed[:12], sealed[12:], binding)),
                token_format,
            )
        return None

    # Invalid proofs and slow decoding must not monopolize the ledger writer.
    # Recheck the receipt under the write lock for concurrent identical calls.
    mint = settings.mint_url.rstrip("/")
    with store._connection() as db:
        if replay := recover(db, store._now()):
            return replay
        if mode != "drain":
            keyset, verified = validate_token(store, db, mint, token)
    with store._transaction() as db:
        now = store._now()
        if replay := recover(db, now):
            return replay
        db.execute(f"DELETE FROM {table} WHERE expires <= ?", (now,))
        if mode == "drain":
            return response(409, "Recovery only. No matching active receipt")
        counts = db.execute(
            f"SELECT COUNT(*) AS total, COUNT(CASE WHEN expires > ? THEN 1 END) "
            f"AS recent FROM {table} WHERE CASE "
            "WHEN substr(lookup, 1, 6) = 'split:' THEN 'split:' "
            "WHEN substr(lookup, 1, 12) = 'consolidate:' THEN 'consolidate:' "
            "ELSE '' END = ?",
            (now + WINDOW - 60, prefix),
        ).fetchone()
        if counts["total"] >= CAPACITY or counts["recent"] >= PER_MINUTE:
            operation = prefix.rstrip(":").capitalize() or "Refresh"
            return response(429, f"{operation} capacity reached. Retry later")

        active = store._keyset_for_unit(keyset.unit, connection=db)
        if active.id != keyset.id:
            raise ClearError("keyset changed")
        result = swap_token(
            store, db, mint, keyset, verified, amount, consolidate=consolidate
        )
        nonce = secrets.token_bytes(12)
        sealed = nonce + cipher.encrypt(nonce, json.dumps(result).encode(), binding)
        db.execute(
            f"INSERT INTO {table} (lookup, binding, sealed, expires) VALUES (?,?,?,?)",
            (lookup, binding.hex(), sealed.hex(), store._now() + WINDOW),
        )
        return token_response(result, token_format)


def validate_token(store, db, mint, token):
    inputs = []
    keyset = None
    for envelope in token if isinstance(token, list) else [token]:
        current, proofs = decode_inputs(
            store, db, mint, envelope, MAX_PROOFS - len(inputs)
        )
        if keyset and (current.unit, current.id) != (keyset.unit, keyset.id):
            raise ClearError("incompatible credits")
        keyset = current
        inputs.extend(proofs)
    # Verify the union once, so overlaps within or across envelopes fail together.
    return keyset, store._verify_inputs(inputs, keyset)


def decode_inputs(store, db, mint, token, remaining):
    def resolve(origin, prefix):
        if origin != mint:
            raise ValueError
        rows = db.execute(
            "SELECT keyset_id FROM cmus WHERE keyset_id LIKE ?", (prefix + "%",)
        ).fetchall()
        if len(rows) != 1:
            raise ValueError
        return rows[0]["keyset_id"]

    try:
        parsed = decode_token_v4(token, resolve_keyset=resolve, max_proofs=remaining)
    except (ValueError, ArithmeticError) as exc:
        raise ClearError("invalid token") from exc
    entry = parsed["token"][0]
    if entry["mint"] != mint or not re.fullmatch("cmu-[0-9a-f]{16}", parsed["unit"]):
        raise ClearError("wrong mint")
    keyset = store._keyset_for_unit(parsed["unit"], connection=db)
    inputs = []
    for item in entry["proofs"]:
        # Accept ordinary bearer secrets only. Structured secrets may carry
        # spending conditions which this endpoint cannot satisfy.
        if (
            item["id"] != keyset.id
            or "witness" in item
            or item["secret"].lstrip().startswith(("[", "{"))
            or len(item["secret"]) > 512
        ):
            raise ClearError("unsupported proof")
        inputs.append(Proof(**item))
    return keyset, inputs


def split_denominations(value, largest):
    # A token may include multiple notes of the highest supported denomination.
    count, remainder = divmod(value, largest)
    if count > MAX_OUTPUTS:
        raise ClearError("too many outputs")
    return [largest] * count + (split_amount(remainder) if remainder else [])


def swap_token(store, db, mint, keyset, verified, payment=None, *, consolidate=False):
    amounts = [proof.amount for proof, _ in verified]
    if consolidate:
        total = sum(amounts)
        if not 0 < total <= MAX_SPLIT_AMOUNT:
            raise ClearError("invalid consolidation")
        amounts = split_denominations(total, max(keyset.public_keys))
        if len(amounts) > MAX_OUTPUTS:
            raise ClearError("too many outputs")
    elif payment is not None:
        total = sum(amounts)
        if not 0 < payment < total <= MAX_SPLIT_AMOUNT:
            raise ClearError("invalid split")
        largest = max(keyset.public_keys)
        paid = split_denominations(payment, largest)
        amounts = paid + split_denominations(total - payment, largest)
        if len(amounts) > MAX_OUTPUTS:
            raise ClearError("too many outputs")
    blinded = [blind_output(n, keyset.id) for n in amounts]
    outputs = [BlindedMessage(**b.payload) for b in blinded]
    store._validate_outputs(outputs, keyset)
    amount = store._swap_amount(verified, outputs)
    signatures = store._commit_swap(db, verified, outputs, keyset, amount)
    proofs = [
        unblind_signature(b, sig, keyset.public_keys[b.amount])
        for b, sig in zip(blinded, signatures, strict=True)
    ]
    # The caller cannot reconstruct outputs. Fail before commit if a local
    # unblinding error would leave it with unusable or already spent proofs.
    replacements = store._verify_inputs([Proof(**p) for p in proofs], keyset)
    store._ensure_unspent(db, replacements)
    result = {
        "mint": mint,
        "unit": keyset.unit,
        "keyset_id": keyset.id,
        "amount": amount,
    }
    if payment is None:
        result["token"] = encode_token_v4(mint=mint, unit=keyset.unit, proofs=proofs)
        return result

    # Verify the complete set above for duplicate or previously spent notes,
    # and the individual legs here before either can leave the transaction.
    for name, leg, value in (
        ("payment", proofs[: len(paid)], payment),
        ("change", proofs[len(paid) :], amount - payment),
    ):
        if sum(p["amount"] for p in leg) != value or any(
            p["id"] != keyset.id for p in leg
        ):
            raise ClearError("invalid split output")
        result[name] = {
            "amount": value,
            "token": encode_token_v4(mint=mint, unit=keyset.unit, proofs=leg),
        }
    return result
