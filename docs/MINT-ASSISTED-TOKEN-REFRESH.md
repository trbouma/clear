# Mint-Assisted Token Refresh

**Experimental implementation · 21 December 2026 · Disabled by default**

[Visitor overview](../website/token-refresh.md) · [Clear402 brief 006](https://github.com/trbouma/clear402/blob/main/docs/006-walletless-funded-agents.md)

[Privacy and trust across mint-assisted operations](MINT-NOTE-PRIVACY.md)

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
| Mint-assisted refresh (opt-in) | The mint constructs the complete replacement and can copy it or link it to the input. | A trusted mint connection and a protected recovery record. |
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

## Mint contract

The opt-in Clear extension `POST /v1/token/refresh` accepts one ordinary bearer V4 token (`cashuB` or `cashub1`) in a private HTTPS request body
and an independent, secret `Idempotency-Key`. The caller pins the trusted
mint origin, canonical CMU and full keyset independently of the token.
Never follow redirects or contact a URL supplied by the token.

1. Bound request size and proof count. Decode locally, resolve short IDs
   unambiguously against this mint and require one supported CMU and
   keyset. Reject foreign, mixed, duplicate, conditional or invalid proofs.
2. Use the same verification and spent-state rules as a normal swap.
   Create fresh outputs for the entire input value. Limit the first
   version to zero fees. Return a fresh token (default `cashuB`) with the mint,
   canonical unit, full keyset ID and amount for client checks.
3. Commit the input spend, output signatures, swap audit and encrypted
   recovery result in **one database transaction**. Both routes use the same
   internal swap commit function. Refresh owns the surrounding transaction
   so that failure to save the result also rolls back the spend.

Nine credits in means nine credits out in the same CMU. Issued, retired
and outstanding totals stay unchanged. The operation grants no treasury
authority and requires no inference request, user account or issuance
approval. Keep model selection and refresh timing in the client.

## A lost response must be recoverable

Before submitting, the client locks the token and durably saves the exact
request and a fresh random 32-byte retry secret in encrypted storage.
Use a different secret from the purchase. **The old token alone must never
retrieve its replacement.** The service that made change already knows it.

For refresh, splitting and consolidation, restore each Acorn Bech32m
envelope to its exact `cashuB` spelling before binding the request. Preserve
Base64 padding, CBOR bytes, split amount and list order. Never normalize
existing `cashuB` inputs or reserialize their proofs for receipt lookup.
The encrypted result remains in standard form. The optional
`X-Clear-Token-Format: bech32m` header controls response presentation only,
including on payment claims. No recovery table migration is required.

The sharing format uses the `cashub` prefix, a separator `1`, one five-bit
word recording the original padding count, the unchanged CBOR bytes in
zero-padded five-bit groups and a six-character Bech32m checksum. Accept
lowercase or uppercase as a whole. The reconstructed token is limited to
128 KiB for Acorn compatibility. Existing smaller HTTP limits still apply.
This is an Acorn extension, distinct from NUT-26 payment requests.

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

## Client protocol

Check `GET /v1/info` for `clear_token_refresh.mode` equal to `on`. Absence
means unavailable. The field is a Clear extension outside the Cashu NUTs.
Use a server-side client. Send JSON with one field, `{"token":"cashuB…"}`,
and a fresh `Idempotency-Key` generated with `secrets.token_hex(32)`
(64 lowercase hex characters). Keep both out of logs, prompts, URLs,
traces and analytics. Never reuse a purchase key or derive it from a token.

The response contains `mint`, `unit`, `keyset_id`, `amount` and `token`.
Decode the new token locally and compare its **own** mint, unit, keyset
and total against the original expectations. Keep the returned value
private. The mint creates one fresh proof per input denomination and
drops the old memo. It accepts 1–128 ordinary proofs, secrets up to 512
characters and at most 65,536 bytes of JSON. Witnesses and structured
spending conditions are unsupported. The mint never fetches token URLs.

| HTTP result | Client action |
| --- | --- |
| 200 | Validate and save the replacement once. A retry can return an already used replacement. |
| 400, 413, 415 | Check the request and the state of the original proofs. A rejected input can already be spent. |
| 409 | Stop and reconcile a conflicting key or unavailable receipt during drain. |
| 429 | Wait and retry the identical operation. Recovery takes priority over new exchanges. |
| 503, disconnect or uncertain outcome | Keep the pending record. Retry with the identical token and private key before expiry. |

## Operator rollout and recovery

1. Leave `CLEAR_TOKEN_REFRESH=off` for ordinary deployments. The route,
   discovery field and refresh operations are absent. The optional receipt
   table is also used by [token splitting](MINT-ASSISTED-TOKEN-SPLITTING.md). No changes to
   existing wallets or treasury authorization are needed.
2. Back up the complete mint. On PostgreSQL, after core installation and
   any import comparison, run `poetry run python -m clear.postgres_admin install-refresh`
   only if the receipt schema is absent, with the dedicated schema owner's `CLEAR_MIGRATION_DATABASE_URL`
   and the existing `CLEAR_POSTGRES_RUNTIME_ROLE`. Keep owner credentials
   outside both services. The installer creates a separate schema in
   the **same database**. SQLite creates the optional table on enablement.
3. Use HTTPS, disable proxy body and credential logging, and rate-limit
   requests at the edge. Set `CLEAR_TOKEN_REFRESH=on` on the public service
   and restart it. The setting covers **all active CMUs**. Check discovery
   and test with disposable notes first. A process handles up to four
   concurrent refresh operations. The database admits up to 60 new swaps
   per minute and 10,000 active refresh receipts across the mint. Split
   capacity is counted independently.
4. Keep receipts and spent proofs together in backups. Clear derives
   separate HMAC values for lookup, token binding and the AES-GCM key
   from the client retry secret. The client must protect that secret
   independently. Database encryption cannot prevent a dishonest mint
   from copying the response. The mint cannot recover a lost retry key.
5. Receipts are available for 24 hours from commit. Expiry leaves the
   replacement spendable but ends recovery. Expired rows are pruned on
   enabled startup and new operations. Backups can retain encrypted copies
   longer. To turn off safely, put **all** instances in `drain` mode,
   leave recovery available for at least 24 hours after the last commit,
   restart in drain mode to prune, then switch to `off`. Keep clocks in sync.
   Never restore a stale ledger over a live mint.

The regression suite covers competing spends, replay after restart,
failure during receipt insertion, independent CMUs, ordinary wallet
spending, SQLite snapshots and PostgreSQL dump/restore. Run it using
`CLEAR_TEST_POSTGRES=1 poetry run pytest` with local PostgreSQL 17 tools.
