# Mint-Assisted Payment Requests

**Experimental Clear pilot · Disabled by default**

The mint implements quote creation, Nostr receipt, status and claim.
Taskwell supports the Clear402 Funding Gateway for Clear Brazil Inference
Credits. Existing wallet transfers remain independent.

[Visitor overview](../website/mint-assisted-payment-requests.md) · [Gateway integration and cutover](GATEWAY-FUNDING-QUOTES.md) · [CMU transfer request profile](CMU-PAYMENT-REQUEST-DESIGN.md)

[Privacy and trust across mint-assisted operations](MINT-NOTE-PRIVACY.md)

## Decision

Let Clear receive existing Mint Notes on behalf of an application. The
application asks its gateway for a quote, displays a QR code, checks status
and collects one replacement token. The mint takes responsibility for the
inbox, validation, settlement and recoverable delivery. This is an optional
alternative to wallet-managed receipt.

The interaction resembles paying a Lightning mint quote. The accounting
differs. OakGate supplies **existing** credits. Clear consumes the inputs
and creates equal-value replacements in one swap. Issued, retired and
circulating totals stay unchanged. A payment event cannot authorize a
treasury quote. Keep the existing issuance endpoints and permissions intact.

## What changes

Today OakGate Wallet and POS use Acorn to create single-use NUT-18
requests. OakGate tracks the request and distinguishes inbox detection
from an accepted receipt backed by wallet history. For other credits, hosted Taskwell can still
build a request, receive encrypted messages through Stroma and contact
the mint to refresh the incoming token. Its SDK also refreshes change
directly after inference.

| Participant | Pilot responsibility |
| --- | --- |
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
