# Mint-Assisted Payment Requests

**Design proposal · Taskwell and Clear402 reference flow**

[Visitor overview](../website/mint-assisted-payment-requests.md) · [Gateway integration and cutover](GATEWAY-FUNDING-QUOTES.md) · [CMU transfer request profile](CMU-PAYMENT-REQUEST-DESIGN.md)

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
from an accepted receipt backed by wallet history. Hosted Taskwell separately
builds a request, receives encrypted messages through Stroma and contacts
the mint to refresh the incoming token. Its SDK also refreshes change
directly after inference.

| Participant | Proposed responsibility |
| --- | --- |
| Taskwell | Own the assignment, private claim credential, user binding and working balance. Display the QR and persist each deposit once. |
| Clear402 | Be Taskwell's only funding and inference API. Discover supported credits, route to approved mints and preserve retry identity. |
| Clear | Create the request, receive the transfer, swap notes, track the quote and recover the same result after interruption. |
| OakGate | Show the payer the credit, amount and recipient. Send through the existing compatible wallet flow. |

Taskwell still knows which credits it holds. It needs neither a relay
subscription nor a Nostr signing key for these payments. Its sign-in and
assignment permissions remain independent.

## Reference transaction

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
   encrypted delivery before advancing its relay cursor. It validates the
   recipient, request ID, amount, credit identity and proofs. Relay
   delivery alone cannot make the balance spendable.
5. Under a quote lock, recheck eligibility and unspent inputs. Commit the
   swap, spent state, audit, encrypted result and paid state together.
   A failed commit leaves no partially consumed batch. An identical
   delivery can recover the recorded outcome.
6. Taskwell claims through Clear402. Verify the returned identity and
   value, then commit the token and unique deposit reference together.
   A lost response or repeated claim must never add another 100.
7. The working balance is now **175**. Optionally ask Clear402 to route
   [consolidation](MINT-ASSISTED-TOKEN-CONSOLIDATION.md) to Clear. Retain
   both tokens if consolidation is unavailable. Reserve both during an
   uncertain exchange and recover before spending. Funding grants no
   permission to run an assignment.

## Proposed contract

These routes are illustrative and unavailable today. Taskwell calls
Clear402. The gateway forwards the operation to Clear using a pinned
destination. Preserve the original mint binding across retries.

| Operation | Intended result |
| --- | --- |
| `POST /v1/payment/quote` | Bind credit, positive integer amount, claim verifier and retry identity. Return a quote ID, public request, expiry and initial state. |
| `GET /v1/payment/quote/{id}` | Return minimal status to an authorized caller. Never return notes or private claim material. |
| `POST /v1/payment/claim` | Require private claim authority. Return one cashuB token, amount, mint, unit and full keyset ID. Repeat claims recover the identical result. |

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

## Trust and rollout

Clear advertises a service identity and supports outbound delivery.
An inbound payment service still needs a provisioned receiver, approved
relays, protected keys, restart-safe cursors and overlapping replay scans.
Bind a dedicated inbox key to the mint service identity where practical.
Keep operator, attestation and treasury signing keys out of the listener.
Check that OakGate permits the advertised relay before a pilot.

The mint sees the incoming and replacement notes. A gateway handling
plaintext bearer tokens or claim secrets can take the value. Keep ordinary
wallet receipt available. Resolve claim verification, acknowledgment,
retention after claim, lost credentials, payer recovery, receiver key
rotation and abuse limits before enabling the service. Never silently
discard an unclaimed paid balance when a retry window ends.

Start disabled with disposable credits. Test duplicate and simultaneous
payments, mixed CMUs, invalid and spent proofs, expiry races, claim attempts
using only the QR, interrupted swaps and gateway failures after commit.
Verify unchanged supply and exactly one local deposit after restart.
Exercise SQLite and multiple receivers on PostgreSQL. Preserve old request
routes until pending payments and direct change refreshes reconcile.
