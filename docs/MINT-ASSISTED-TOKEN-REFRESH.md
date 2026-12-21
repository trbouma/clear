# Mint-Assisted Token Refresh

**Design proposal · 21 December 2026 · No new endpoint is available**

[Visitor overview](../website/token-refresh.md) · [Clear402 brief 006](https://github.com/trbouma/clear402/blob/main/docs/006-walletless-funded-agents.md)

## Why refresh change?

An agent pays ten Inference Credits for a one-credit answer. The payment
service returns nine credits in a Cashu token. The agent can store the
token securely, but the service could have kept a copy. The same issue
applies to the original token supplied by a sponsor.

A refresh exchanges all the old Mint Notes for fresh ones of equal value.
Once the swap commits, copies of the old notes cannot spend those nine
credits. If another holder spends first, refresh cannot recover the loss.
Checking proof state alone leaves the copies spendable.

## Who creates the replacement?

| Approach | Where the new bearer secrets are created | What the agent needs |
| --- | --- | --- |
| Reuse change directly | The payment service created the change and may retain it. | Secure token storage and purchase recovery. |
| Mint-assisted refresh (proposed) | The mint constructs the complete replacement and can copy it or link it to the input. | A trusted mint connection and a protected recovery record. |
| Local refresh helper (proposed packaging) | Client code creates the secrets and unblinds signatures locally. | Cashu operations and durable swap recovery, without an Acorn identity or relay. |
| Wallet swap (available) | The holder’s wallet performs the same local blinding and unblinding. | A compatible wallet that manages proofs, balances and recovery. |

Local blinding hides the new secrets from the mint during the swap. The mint
still sees presented inputs, checks spent state and signs outputs. Timing
and amounts can still reveal links. A wallet and a local helper have the
same privacy boundary for this operation.

Clear already exposes `POST /v1/swap`. In `src/clear/treasury.py`,
`swap_token_for_amount` illustrates client-side output preparation and
unblinding. A small local helper could reuse those operations with durable
recovery. Prefer this path when a client can run a Cashu library. Offer
mint assistance only by explicit choice, with no silent fallback.

## Proposed mint contract

An opt-in Clear extension, provisionally `POST /v1/token/refresh`, would
accept one ordinary bearer `cashuB` token in a private HTTPS request body
and an independent, secret `Idempotency-Key`. The caller pins the trusted
mint origin, canonical CMU and full keyset independently of the token.
Never follow redirects or contact a URL supplied by the token.

1. Bound request size and proof count. Decode locally, resolve short IDs
   unambiguously against this mint and require one supported CMU and
   keyset. Reject foreign, mixed, duplicate, conditional or invalid proofs.
2. Use the same verification and spent-state rules as a normal swap.
   Create fresh outputs for the entire input value. Limit the first
   version to zero fees. Return a fresh `cashuB` token with the mint,
   canonical unit, full keyset ID and amount for client checks.
3. Commit the input spend, output signatures, swap audit and encrypted
   recovery result in **one database transaction**. The existing store
   swap owns its transaction. Saving a result after that call would leave
   a crash window and requires a different transaction boundary.

Nine credits in means nine credits out in the same CMU. Issued, retired
and outstanding totals stay unchanged. The operation grants no treasury
authority and requires no inference request, user account or issuance
approval. Keep model selection and refresh timing in the client.

## A lost response must be recoverable

Before submitting, the client locks the token and durably saves the exact
request and a fresh random 32-byte retry secret in encrypted storage.
Use a different secret from the purchase. **The old token alone must never
retrieve its replacement.** The service that made change already knows it.

Bind a protected lookup of the secret to a digest of the request. Check
for a committed retry before rejecting spent inputs. An identical retry
returns the same encrypted-at-rest result over HTTPS. Reject a changed
request under the same key. A different key racing the same proofs may
win only once and cannot retrieve the winner’s result. Serialize concurrent
retries across mint instances.

On timeout, retry the same operation. Validate the returned identity and
proof total, then atomically replace the pending record with the fresh
token. Never resurrect an older token on a late response. If recovery
fails, stop and reconcile. Clear’s `/v1/restore` returns blinded signatures
for known outputs. A token-only caller lacks the client secrets needed to
turn those signatures into spendable notes.

## Conditions for a pilot

- Define a recovery window, key protection, deletion and backup policy.
  Losing the secret or exceeding the window can mean permanent loss.
  Encryption at rest cannot prevent a dishonest mint from keeping a copy.
- Exclude tokens and retry secrets from logs, traces, caches and analytics.
  Require TLS, no-store responses, rate limits and bounded storage.
- Test on disposable balances. Race refresh against ordinary spending,
  interrupt before and after commit, restart and retry across instances.
  Verify one swap, one recoverable result, unchanged supply, rejection of
  spent copies and no disclosure to a caller with only the old token.
- Verify malformed, foreign and mixed inputs leave all proofs untouched.
  Confirm existing wallet swaps work with the extension disabled.
