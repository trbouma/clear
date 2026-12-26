# Mint-Assisted Payment Requests

**Experimental Clear pilot · Disabled by default**

**Clear makes NUT-18 payment reception available as a service.**

A payer’s wallet can pay a standard Cashu payment request while a small
terminal uses three HTTPS operations to receive the proceeds. The terminal
requests a quote, checks its status and claims a token. Clear runs the
Nostr inbox, verifies the incoming proofs and settles the transfer.

[Visitor overview](../website/mint-assisted-payment-requests.md) · [Gateway integration and cutover](GATEWAY-FUNDING-QUOTES.md) · [CMU transfer request profile](CMU-PAYMENT-REQUEST-DESIGN.md)

[Privacy and trust across mint-assisted operations](MINT-NOTE-PRIVACY.md)

## Decision

An application can delegate receipt of existing Mint Notes to Clear,
directly as the Waveshare POS does or through Clear402 as Taskwell does.
The application remains responsible for protecting the claim secret,
presenting the correct request and saving the resulting token exactly once.
A wallet can still [receive payments itself](CMU-PAYMENT-REQUEST-DESIGN.md).

The interaction resembles paying a Lightning mint quote. The accounting
differs. OakGate supplies **existing** credits. Clear consumes the inputs
and creates equal-value replacements in one swap. Issued, retired and
circulating totals stay unchanged. A payment event cannot authorize a
treasury quote. Keep the existing issuance endpoints and permissions intact.

## What NUT-18 defines and what Clear provides

[Cashu NUT-18](https://github.com/cashubtc/nuts/blob/main/18.md) defines
the exchange between the payer and the receiver. In this pilot Clear acts
as the receiver on the application’s behalf.

| Part of the exchange | NUT-18 | Clear pilot |
| --- | --- | --- |
| Request | `creqA` encodes a CBOR payment request using URL-safe Base64. | Clear creates an exact-amount quote and supplies a single-use request for the selected Clear Mint Unit. |
| Correlation | The request’s `i` field supplies the payment payload’s top-level `id`. | Clear uses the quote ID for both fields and looks up the corresponding record in its shared inbox. |
| Delivery | The Nostr transport identifies an `nprofile` destination and can specify NIP-17. | Clear operates the receiving key and relay connection, validates the proofs and swaps them for equal value. |
| Application access | The specification leaves the receiver’s internal API to the implementation. | Clear provides [quote creation, status and recoverable claim](#mint-api) with a private collection credential. |

**The quote ID is the payment ID.** The payer returns this public reference
with the proofs. Only the collecting client needs the private credential.
The payer does not need to call Clear’s quote or claim endpoints.

The QR code and the compact Waveshare Bluetooth exchange present the request
to the payer. The payment itself travels over Nostr in both cases. The
Bluetooth format is specific to SmartThing and OakGate. The live test
establishes interoperability with OakGate. Other wallets would need support
for the requested unit, mint and NIP-17 delivery, and separate testing.

## Direct collection with the Waveshare POS and OakGate

In the [SmartThing 006 pilot](https://smartthing.safebox.dev/milestone-006/),
a Waveshare ESP32-S3 collected one Inference Credit from an OakGate wallet.
The terminal contacted Clear Brazil directly over HTTPS. Clear operated
the Nostr inbox. The terminal needed neither a relay connection nor a
Nostr key.

### Follow one reference through the system

The following ID is synthetic. Each row carries the same 16 bytes.

| Boundary | Field | Example value |
| --- | --- | --- |
| Clear quote response | `quote` | `00112233445566778899aabbccddeeff` |
| Decoded NUT-18 request | `i` | `00112233445566778899aabbccddeeff` |
| Acorn wallet | `request.payment_id` | `00112233445566778899aabbccddeeff` |
| Decrypted payment JSON | top-level `id` | `00112233445566778899aabbccddeeff` |
| Clear PostgreSQL record | `clear_payments.requests.quote` | `00112233445566778899aabbccddeeff` |

The Nostr event ID identifies a delivery. Each `proofs[].id` identifies
a signing keyset. Neither field selects a quote. Multiple open requests
can share the same payment receiver, amount and credit unit.

### From quote to stored Mint Note

1. **Save recovery material.** Before any network call, the
   [Waveshare POS](https://github.com/trbouma/smartthing/blob/main/src/pos.cpp)
   saves an independent retry key and claim secret. It calls
   `POST /v1/payment/quote` with the retry key in `Idempotency-Key`, the
   claim verifier in `claim_hash`, amount `1`, unit `cmu-008057f10479383f`
   and the full Clear Brazil Inference Credits keyset ID.
2. **Create the quote.** Clear validates the active keyset and generates
   a random 128-bit reference. It stores the reference, verifier, retry
   digest, mint, unit, keyset, amount, receiver, relay and deadline. The
   initial state is `UNPAID`. The response includes the public `quote`
   and the encoded `request`.
3. **Encode the destination and reference.** Clear’s `request_code`
   writes the quote reference to `i`, amount to `a`, unit to `u` and
   the allowed mint list to `m`. It sets `s=true` for single use
   and `mp=false` to require proofs from a listed mint.
   The Nostr transport in `t` specifies NIP-17 and an `nprofile` containing
   the dedicated payment public key and `wss://spurline.safebox.dev`.
   Clear encodes the request as canonical CBOR and URL-safe Base64 with
   the `creqA` prefix.
4. **Present the same request two ways.** The terminal checks the terms
   before showing the QR. Bluetooth carries the 16-byte reference and
   four-byte big-endian Unix expiry. OakGate reconstructs the request
   using the fixed one-credit profile. The payer compares the eight
   characters on both screens and reviews the amount. Switching readers
   does not create another quote.
5. **Return the reference with payment.** When OakGate reads the request,
   [Acorn’s decoder](https://github.com/trbouma/safebox-acorn/blob/main/acorn/payment_request.py)
   supplies the payment ID to
   [the wallet sender](https://github.com/trbouma/safebox-acorn/blob/main/acorn/acorn.py).
   After approval the sender copies it to the top-level `id` alongside `mint`, `unit`
   and `proofs`. It sends a kind 14 message inside an encrypted kind 1059
   gift wrap to Clear’s payment identity via the specified relay.
6. **Resolve and validate.** Clear polls the relay for kind 1059 events
   addressed to its receiver. It unwraps each message, checks the inner
   kind and recipient and matches `data["id"]` against open quotes.
   `detect` looks up the row by `quote`, checks the deadline, configured
   receiver, relay, mint, unit, keyset and exact total, and verifies that
   the proofs are valid and unspent. It saves the encrypted candidate and
   the event ID as `DETECTED`. The public reference alone cannot pay a quote.
7. **Settle once.** Clear rechecks the candidate, deadline, active keyset
   and unspent inputs under the ledger writer lock. It spends the input
   proofs, creates equal-value replacements and commits the encrypted
   result and `PAID` state in the same transaction. The mint can resume a
   detected candidate after a restart.
8. **Check status.** The terminal polls `GET /v1/payment/quote/{id}`
   with its private bearer credential, waiting five seconds between
   completed checks. Clear hashes the supplied secret and compares it
   with the stored verifier. Status reports the terms without the token.
   The terminal shows **In transit** on detection and waits for settlement.
9. **Claim and save.** The POS posts the quote ID to
   `POST /v1/payment/claim` with the same credential. Clear serves the
   saved `cashuB` token and records `CLAIMED`. The POS validates the token,
   checks for duplicate proofs and saves the receipt and removal of the
   pending request together. It reads back the saved data before showing
   **Payment received**. A lost response can be recovered with the same
   quote and secret.

**What the pilot verified.** On 26 December 2026 the terminal’s stored
count rose from zero to one. Clear Brazil reported a matching claimed
one-credit request. USB status exposes no quote ID, so the observations
agree by amount and sequence. The [contract tests](../tests/test_payment_requests.py)
verify the exact ID mapping and claim authorization in
[Clear’s implementation](../src/clear/payments.py). A later sweep of two
stored credits into OakGate was a separate wallet swap. Claiming a
payment does not automatically transfer it back to the payer.

## What changes

Today OakGate Wallet and POS use Acorn to create single-use NUT-18
requests. OakGate tracks the request and distinguishes inbox detection
from an accepted receipt backed by wallet history. For other credits, hosted Taskwell can still
build a request, receive encrypted messages through Stroma and contact
the mint to refresh the incoming token. Its SDK also refreshes change
directly after inference.

| Participant | Pilot responsibility |
| --- | --- |
| Waveshare POS | Save the claim secret, present one public request, poll Clear directly and store the claimed token once. |
| Taskwell | Own the assignment, private claim credential, user binding and working balance. Display the QR and persist each deposit once. |
| Clear402 | Handle gateway funding and inference calls. Discover supported credits, route to approved mints and preserve retry identity. |
| Clear | Create the request, receive the transfer, swap notes, track the quote and recover the same result after interruption. |
| OakGate | Show the payer the credit, amount and recipient. Send through the existing compatible wallet flow. |

Taskwell still knows which credits it holds. It needs neither a relay
subscription nor a Nostr signing key for these payments. Its sign-in and
assignment permissions remain independent.

## Gateway transaction

1. Taskwell has 75 Inference Credits from Clear Brazil. Before requesting
   another 100, it saves a random creation retry key and a separate private
   claim credential in the user's protected working state.
2. Clear402 resolves the selected credit to an approved mint, canonical
   CMU and full keyset. Clear binds that identity, the exact amount,
   expiry, receiving identity, unique request ID and claim verifier to the
   quote. Repeating creation with the same binding returns the same quote.
3. Taskwell displays the public QR. Use the existing NUT-18 profile with a
   fixed amount, strict mint list, single-use flag and NIP-17 transport.
   Include the designated receiving public key and approved relay in the
   receiver profile. Test the encoding against OakGate's scanner. Never
   include the claim credential, user identity or assignment in the QR.
4. OakGate sends 100 credits. A Clear receiver durably records the
   encrypted candidate and rescans the open request window. It validates the
   recipient, request ID, amount, credit identity and proofs. Relay
   delivery alone cannot make the balance spendable.
5. Under a quote lock, recheck eligibility and unspent inputs. Commit the
   swap, spent state, audit, encrypted result and paid state together.
   A failed commit leaves no partially consumed batch. An identical
   delivery can recover the recorded outcome.
6. Taskwell can reserve its 75 credits and include them in the claim.
   Clear402 claims the 100-credit token and requests a separate
   [consolidation](MINT-ASSISTED-TOKEN-CONSOLIDATION.md) at Clear.
   Both services see the inputs and replacement. If the original balance
   cannot fit the claim, Taskwell can claim just the deposit instead.
7. Taskwell verifies the returned identity and amount and commits the
   token and deposit reference together. The balance is **175**. A retry
   must never add another 100. Recover uncertain claims with the same
   credentials and inputs. Funding grants no permission to run an assignment.

## Mint API

Discover `clear_payment_requests` via `GET /v1/info`. The following routes
belong to Clear. In the gateway flow only Clear402 contacts
them. This pilot accepts exact payments of existing credits, with zero
fee. It neither issues new credits nor consolidates an existing balance.

| Operation | Intended result |
| --- | --- |
| `POST /v1/payment/quote` | Bind credit, positive integer amount, claim verifier and retry identity. Return a quote ID, public request, expiry and initial state. |
| `GET /v1/payment/quote/{id}` | Return minimal status to an authorized caller. Never return notes or private claim material. |
| `POST /v1/payment/claim` | Require private claim authority. Return one cashuB token, amount, mint, unit and full keyset ID. Repeat claims recover the identical result. |

### Client contract

Generate two independent private 32-byte random values. Persist them and
the intended credit identity securely before calling Clear. Send the first
as the 64 lowercase hexadecimal characters of `Idempotency-Key`. Compute
`claim_hash` as the lowercase hexadecimal SHA-256 digest of the **raw
bytes** of the second. Do not hash its text representation. Send JSON
with exactly these fields. Values below are abbreviated.

```json
{"unit":"cmu-…","keyset_id":"01…","amount":100,"claim_hash":"…"}
```

A successful creation returns `quote`, `status`, `mint`, `unit`, `keyset_id`,
`amount`, `expires` (Unix seconds) and, while unpaid, `request`. Check all
terms and the expected payment receiver and relay before displaying that
single-use `creqA` string as a QR code. The request ID is the quote ID.
Remove the QR at expiry or detection. The deadline is enforced by Clear,
so an old QR image can still be scanned after it expires.

Use `Authorization: Bearer <second-value-as-lowercase-hex>` for status and
claim. This per-quote credential authorizes collection. Never place it
in the QR or send it to a model. The claim body contains only
`{"quote":"…"}`. A successful claim adds `token` to the terms and returns
`CLAIMED`. Store that cashuB token once by quote ID. Repeated claims
return the original token even after it is spent.

Creation retries with the same key and terms return current state.
A mismatch, new creation during drain or premature claim returns 409.
A wrong credential or unknown quote returns 404 with valid header syntax.
Malformed requests return 400, oversized bodies 413 and incorrect media
types 415. On 429, 503 or transport failure back off and repeat the
identical request. Never initiate a second transfer to resolve uncertainty.

Keep credentials out of URLs, telemetry and logs. Suppress caching of
sensitive responses. Never forward an arbitrary client-supplied mint URL.

| State | Meaning |
| --- | --- |
| UNPAID | Open for one exact payment. |
| DETECTED | A candidate arrived. Show progress only. An invalid candidate must not block a valid payment. |
| PAID | The swap and recoverable token committed. Unpaid expiry no longer applies. |
| CLAIMED | An authorized claim was served. Retain replay protection and recovery even if the response was lost. |
| EXPIRED | The unpaid deadline passed before settlement. Reject new settlement and preserve payer recovery. |

Serialize expiry and settlement against the same quote. At most one
distinct payment can win. Deduplicate by request and proof identity as
well as event ID. Never combine partial payments or accept an overpayment
in the pilot. For late, conflicting or rejected transfers, leave unspent
inputs intact and provide a payer reconciliation path. A wallet can
already have handed over bearer notes when a relay message is rejected.
A timeout by itself cannot prove that those notes are safe to reuse.

## Operator rollout

1. Back up the ledger and secrets. Rehearse on a disposable clone. Keep
   `CLEAR_PAYMENT_REQUESTS=off` while deploying. Off registers no routes,
   listener or discovery entry and needs no additional tables.
2. PostgreSQL requires the owner to run
   `python -m clear.postgres_admin install-payments` once with
   `CLEAR_MIGRATION_DATABASE_URL` and `CLEAR_POSTGRES_RUNTIME_ROLE` set.
   This adds only `clear_payments.requests` and its index in an independent
   schema. Existing refresh grants are insufficient. SQLite creates the
   optional table on activation. See [data schema](CLEAR-MINT-DATA-SCHEMA.md).
3. Provision a dedicated private `CLEAR_PAYMENT_NSEC` through protected
   configuration. Keep it separate from treasury, root and service
   attestation keys. Set `CLEAR_PAYMENT_RELAY` to an approved public
   `wss://` relay that OakGate allows. The receiver signs relay challenges.
   Compare the advertised receiver with the provisioned key. Never share
   this inbox between independent deployments. Protect the mint master
   secret and include it in recovery planning.
4. Restrict the pilot to trusted callers at the reverse proxy. Use TLS,
   rate limits and no credential or payload logging. Quote creation has
   no customer API key. The service accepts four simultaneous HTTP
   operations per process, 60 new quotes per minute and 10,000 total
   retained quotes per ledger. No automatic deletion is performed.
   Capacity exhaustion stops new quotes while leaving claims available.
5. Set `CLEAR_PAYMENT_REQUESTS=on` on the public service and recreate it.
   Verify discovery, authenticated relay delivery, settlement and claim
   with test credits. An HTTP health check cannot verify relay access.
   Set `drain` to stop new quotes while retaining receipt and claim.
   Resolve all outstanding transfers and confirm recipients saved their
   tokens before disabling or changing the inbox. Off suspends recovery
   access and preserves the database.

## Pilot boundaries

Requests expire after 300 seconds. Settlement checks the deadline under
the ledger writer lock. A validated candidate is encrypted before
settlement. After restart the listener retries detected candidates and
rescans open requests every four seconds. This pilot targets OakGate's
current-time kind 1059 wrappers with a 60-second skew allowance. It scans
up to four pages of 128 messages per poll. Heavy relay traffic, many
messages in the same second, randomized older timestamps or outages can
prevent timely delivery. Keep this a limited pilot.

The mint sees both sides of the swap. A gateway handling plaintext tokens
or claim secrets can take the value. There is no automatic refund or
secret reset. Late and competing payments require payer reconciliation
using the original delivery and proof states. Preserve claim credentials
and the encrypted ledger. Before wider rollout, resolve payer recovery,
abuse controls, long-term retention and acknowledgment of durable receipt.
