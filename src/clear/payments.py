"""Opt-in receipt of existing credits. No treasury or issuance operations."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager, suppress
from threading import BoundedSemaphore

import cbor2
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from stroma import BasicKeySigner, Entities, GiftWrap, Keys, RelayClient

from clear import payment_schema
from clear.refresh import (
    MAX_BODY,
    MAX_PROOFS,
    requested_format,
    response,
    swap_token,
    token_response,
    validate_token,
)
from clear.store import ClearError
from clear.tokens import encode_token_v4

LOG = logging.getLogger(__name__)
QUOTE = "/v1/payment/quote"
CLAIM = "/v1/payment/claim"
POLL_SECONDS = 4
WINDOW = 300
MAX_AMOUNT = 2**31 - 1
MAX_QUOTES = 10000
RATE = 60
HEX = re.compile("[0-9a-f]{64}")


def unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def request_code(row):
    profile = Entities.encode(
        "nprofile", {"pubkey": row["receiver"], "relay": [row["relay"]]}
    )
    payload = {
        "i": row["quote"],
        "a": row["amount"],
        "u": row["unit"],
        "m": [row["mint"]],
        "mp": False,
        "s": True,
        "d": "Clear credit transfer",
        "t": [{"t": "nostr", "a": profile, "g": [["n", "17"]]}],
    }
    return (
        "creqA"
        + base64.urlsafe_b64encode(cbor2.dumps(payload, canonical=True)).decode()
    )


def payment_token(data, row):
    if data["mint"] != row["mint"] or data["unit"] != row["unit"]:
        raise ValueError
    proofs = data["proofs"]
    if not isinstance(proofs, list) or not 1 <= len(proofs) <= MAX_PROOFS:
        raise ValueError
    notes = []
    for p in proofs:
        if p["id"] != row["keyset_id"] or p.get("witness") is not None:
            raise ValueError
        notes.append({k: p[k] for k in ("id", "secret", "amount", "C")})
    token = encode_token_v4(mint=row["mint"], unit=row["unit"], proofs=notes)
    if sum(n["amount"] for n in notes) != row["amount"]:
        raise ValueError
    return token


def state(row, now):
    if row["state"] in ("UNPAID", "DETECTED") and row["expires"] <= now:
        return "EXPIRED"
    return row["state"]


def describe(row, now):
    return dict(
        quote=row["quote"],
        status=state(row, now),
        mint=row["mint"],
        unit=row["unit"],
        keyset_id=row["keyset_id"],
        amount=row["amount"],
        expires=row["expires"],
    )


def authorized(row, verifier):
    return row and hmac.compare_digest(row["verifier"], verifier)


class Payments:
    def __init__(self, store, settings):
        self.store = store
        self.table = (
            "clear_payments.requests" if store.postgres_url else "payment_requests"
        )
        self.slots = BoundedSemaphore(4)
        self.mode = settings.payment_requests
        self.mint = settings.mint_url.rstrip("/")
        keys = Keys(priv_k=settings.payment_nsec)
        self.receiver = keys.public_key_hex()
        signer = BasicKeySigner(keys)
        self.wrapper = GiftWrap(signer)
        self.url = settings.payment_relay
        self.relay = RelayClient(
            self.url, signer=signer, timeout=8, max_msg_size=2 * MAX_BODY
        )
        self.cipher = AESGCM(
            hmac.digest(
                settings.master_secret.encode(), b"clear/payment-receipts/v1", "sha256"
            )
        )

    def discovery(self):
        return {
            "clear_payment_requests": {
                "mode": self.mode,
                "quote": QUOTE,
                "status": QUOTE + "/{quote}",
                "claim": CLAIM,
                "receiver": self.receiver,
                "relay": self.url,
                "fee": 0,
                "expires_in": WINDOW,
                "max_amount": MAX_AMOUNT,
                "max_proofs": MAX_PROOFS,
                "encoding": "creqA",
            }
        }

    def initialize(self):
        with self.store._transaction() as db:
            if self.store.postgres_url:
                if not db.execute("""
                    SELECT 1 WHERE has_schema_privilege('clear_payments','USAGE')
                    AND has_table_privilege('clear_payments.requests','INSERT')
                    AND has_table_privilege('clear_payments.requests','SELECT')
                    AND NOT has_table_privilege('clear_payments.requests','DELETE')
                    AND NOT has_table_privilege('clear_payments.requests','UPDATE')
                    AND has_column_privilege('clear_payments.requests','state','UPDATE')
                    AND has_column_privilege('clear_payments.requests','event','UPDATE')
                    AND has_column_privilege(
                        'clear_payments.requests','sealed','UPDATE')
                """).fetchone():
                    raise RuntimeError("check payment request grants")
            else:
                db.execute(payment_schema.SQLITE_TABLE)
                db.execute(payment_schema.SQLITE_INDEX)
            if db.execute(
                f"""SELECT 1 FROM {self.table}
                WHERE state IN ('UNPAID','DETECTED') AND expires>?
                AND (receiver<>? OR relay<>? OR mint<>?) LIMIT 1""",
                (self.store._now(), self.receiver, self.url, self.mint),
            ).fetchone():
                raise RuntimeError("drain outstanding requests before changing inbox")

    def lookup(self, db, ref):
        return db.execute(
            f"SELECT * FROM {self.table} WHERE quote=?", (ref,)
        ).fetchone()

    def create(self, data, retry):
        amount, unit, kid, verifier = (
            data[k] for k in ("amount", "unit", "keyset_id", "claim_hash")
        )
        if (
            type(amount) is not int
            or not 0 < amount <= MAX_AMOUNT
            or not re.fullmatch("cmu-[0-9a-f]{16}", unit)
            or not re.fullmatch("[0-9a-f]{66}", kid)
            or not HEX.fullmatch(verifier)
        ):
            raise ValueError
        digest = hashlib.sha256(bytes.fromhex(retry)).hexdigest()
        if hmac.compare_digest(digest, verifier):
            raise ValueError
        with self.store._transaction() as db:
            now = self.store._now()
            row = db.execute(
                f"SELECT * FROM {self.table} WHERE retry=?", (digest,)
            ).fetchone()
            if row:
                if (
                    not authorized(row, verifier)
                    or row["unit"] != unit
                    or row["keyset_id"] != kid
                    or row["amount"] != amount
                    or row["mint"] != self.mint
                ):
                    return response(409, "Quote retry does not match")
            else:
                if self.mode != "on":
                    return response(409, "Draining existing requests")
                key = self.store._keyset_for_unit(unit, connection=db)
                if key.id != kid:
                    raise ValueError
                counts = db.execute(
                    f"""SELECT count(*) AS total,
                    count(CASE WHEN created>? THEN 1 END) AS recent
                    FROM {self.table}""",
                    (now - 60,),
                ).fetchone()
                if counts["total"] >= MAX_QUOTES or counts["recent"] >= RATE:
                    return response(429, "Payment request capacity reached")
                ref = secrets.token_hex(16)
                db.execute(
                    f"""INSERT INTO {self.table}
                    (quote,retry,verifier,mint,unit,keyset_id,amount,receiver,
                     relay,created,expires,state)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,'UNPAID')""",
                    (
                        ref,
                        digest,
                        verifier,
                        self.mint,
                        unit,
                        kid,
                        amount,
                        self.receiver,
                        self.url,
                        now,
                        now + WINDOW,
                    ),
                )
                row = self.lookup(db, ref)
            result = describe(row, now)
            if result["status"] == "UNPAID":
                result["request"] = request_code(row)
            return response(200, result)

    def crypt(self, row, purpose, plaintext=None):
        aad = json.dumps(
            [
                purpose,
                row["quote"],
                row["verifier"],
                row["mint"],
                row["unit"],
                row["keyset_id"],
                row["amount"],
            ]
        ).encode()
        if plaintext is not None:
            nonce = secrets.token_bytes(12)
            return (nonce + self.cipher.encrypt(nonce, plaintext.encode(), aad)).hex()
        raw = bytes.fromhex(row["sealed"])
        return self.cipher.decrypt(raw[:12], raw[12:], aad).decode()

    def read(self, ref, verifier, claim, token_format="cashuB"):
        with self.store._connection() as db:
            row = self.lookup(db, ref)
        if not authorized(row, verifier):
            return response(404, "Unknown payment request")
        result = describe(row, self.store._now())
        if not claim:
            return response(200, result)
        if result["status"] not in ("PAID", "CLAIMED"):
            return response(409, "Payment is not settled")
        # A claim is intrinsically idempotent. Never spend again on replay.
        result.update(token=self.crypt(row, "result"), status="CLAIMED")
        if row["state"] == "PAID":
            with self.store._transaction() as db:
                db.execute(
                    f"""UPDATE {self.table} SET state='CLAIMED'
                    WHERE quote=? AND state='PAID'""",
                    (ref,),
                )
        return token_response(result, token_format)

    def register(self, app):
        app.state.payments = self

        @app.post(QUOTE)
        async def create(request: Request):
            return await self.handle(request, "create")

        @app.get(QUOTE + "/{quote}")
        async def status(request: Request, quote: str):
            return await self.handle(request, "status", quote)

        @app.post(CLAIM)
        async def claim(request: Request):
            return await self.handle(request, "claim")

    async def handle(self, request, op, ref=None):
        if not self.slots.acquire(blocking=False):
            return response(429, "Busy. Retry the identical request")
        try:
            async with asyncio.timeout(15):
                return await self.dispatch(request, op, ref)
        except TimeoutError:
            return response(503, "Outcome unknown. Retry the identical request")
        finally:
            self.slots.release()

    async def dispatch(self, request, op, ref):
        try:
            if op != "status":
                if (
                    request.headers.get("content-type", "").split(";")[0]
                    != "application/json"
                ):
                    return response(415, "Expected application/json")
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 2048:
                        return response(413, "Request too large")
                    body.extend(chunk)
                data = json.loads(body, object_pairs_hook=unique)
                fields = (
                    {"unit", "amount", "keyset_id", "claim_hash"}
                    if op == "create"
                    else {"quote"}
                )
                if not isinstance(data, dict) or data.keys() != fields:
                    raise ValueError
                if op == "create":
                    (retry,) = request.headers.getlist("idempotency-key")
                    if not HEX.fullmatch(retry):
                        raise ValueError
                    return await run_in_threadpool(self.create, data, retry)
                ref = data["quote"]
            (auth,) = request.headers.getlist("authorization")
            if not re.fullmatch("Bearer [0-9a-f]{64}", auth) or not re.fullmatch(
                "[0-9a-f]{32}", ref
            ):
                raise ValueError
            verifier = hashlib.sha256(bytes.fromhex(auth[7:])).hexdigest()
            token_format = requested_format(request) if op == "claim" else "cashuB"
            return await run_in_threadpool(
                self.read, ref, verifier, op == "claim", token_format
            )
        except (TypeError, ValueError, RecursionError):
            return response(400, "Invalid payment request")
        except Exception:
            return response(503, "Outcome unknown. Retry the identical request")

    def detect(self, data, event):
        ref = data["id"]
        if not re.fullmatch("[0-9a-f]{32}", ref):
            return
        with self.store._connection() as db:
            row = self.lookup(db, ref)
            if not row or state(row, self.store._now()) != "UNPAID":
                return
            if (row["receiver"], row["relay"], row["mint"]) != (
                self.receiver,
                self.url,
                self.mint,
            ):
                return
            token = payment_token(data, row)
            _, verified = validate_token(self.store, db, self.mint, token)
            self.store._ensure_unspent(db, verified)
        # Persist the validated candidate before announcing detection. A
        # restart can settle it without the relay retaining another copy.
        with self.store._transaction() as db:
            db.execute(
                f"""UPDATE {self.table} SET state='DETECTED',event=?,sealed=?
                WHERE quote=? AND state='UNPAID' AND expires>?""",
                (event, self.crypt(row, "candidate", token), ref, self.store._now()),
            )
        self.settle(ref)

    def settle(self, ref):
        with self.store._connection() as db:
            row = self.lookup(db, ref)
            if not row or state(row, self.store._now()) != "DETECTED":
                return
            token = self.crypt(row, "candidate")
            key, verified = validate_token(self.store, db, self.mint, token)
            if (
                key.id != row["keyset_id"]
                or key.unit != row["unit"]
                or sum(p.amount for p, _ in verified) != row["amount"]
            ):
                raise ClearError("invalid candidate")
        with self.store._transaction() as db:
            current = self.lookup(db, ref)
            if (
                state(current, self.store._now()) != "DETECTED"
                or current["event"] != row["event"]
            ):
                return
            active = self.store._keyset_for_unit(key.unit, connection=db)
            if active.id != key.id:
                raise ClearError("inactive credit")
            try:
                self.store._ensure_unspent(db, verified)
            except ClearError:
                # A concurrent spend won before this transaction began.
                db.execute(
                    f"""UPDATE {self.table} SET state='UNPAID',
                    event=NULL,sealed=NULL WHERE quote=?""",
                    (ref,),
                )
                return
            result = swap_token(self.store, db, self.mint, key, verified)
            if result["amount"] != row["amount"]:
                raise ClearError("unbalanced payment")
            db.execute(
                f"""UPDATE {self.table} SET state='PAID',sealed=?
                WHERE quote=?""",
                (self.crypt(row, "result", result["token"]), ref),
            )

    def pending(self):
        with self.store._connection() as db:
            return db.execute(
                f"""SELECT quote,state,created FROM {self.table}
                WHERE state IN ('UNPAID','DETECTED') AND expires>?
                ORDER BY created""",
                (self.store._now(),),
            ).fetchall()

    async def poll(self):
        rows = await run_in_threadpool(self.pending)
        waiting = set()
        for row in rows:
            if row["state"] == "DETECTED":
                try:
                    await run_in_threadpool(self.settle, row["quote"])
                except Exception:
                    LOG.warning("Payment settlement deferred")
            else:
                waiting.add(row["quote"])
        if not waiting:
            return
        # Replay the open quote window on every poll. Acorn/Taskwell use
        # current outer timestamps. Allow clock skew and bounded relay pages.
        since = rows[0]["created"] - 60
        until = self.store._now() + 60
        for _ in range(4):
            events = await self.relay.query(
                {
                    "kinds": [1059],
                    "#p": [self.receiver],
                    "since": since,
                    "until": until,
                    "limit": 128,
                }
            )
            for event in events:
                try:
                    if event.kind != 1059 or len(event.content) > 2 * MAX_BODY:
                        continue
                    msg = await self.wrapper.unwrap(event)
                    if (
                        msg.kind != 14
                        or msg.tags.get_tag_value_pos("p") != self.receiver
                        or len(msg.content.encode()) > MAX_BODY
                    ):
                        continue
                    data = json.loads(msg.content, object_pairs_hook=unique)
                    if data["id"] not in waiting:
                        continue
                except Exception:
                    continue
                try:
                    await run_in_threadpool(self.detect, data, event.id)
                except (ValueError, TypeError, KeyError, ArithmeticError):
                    continue
                except Exception:
                    LOG.warning("Payment processing deferred")
            if len(events) < 128:
                break
            until = min(int(e.created_at) for e in events) - 1
            if until < since:
                break

    async def run(self):
        while True:
            try:
                await self.poll()
            except Exception:
                LOG.warning("Payment inbox unavailable, retrying")
            await asyncio.sleep(POLL_SECONDS)

    @asynccontextmanager
    async def listen(self):
        await run_in_threadpool(self.initialize)
        task = asyncio.create_task(self.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
