# Mint-Assisted Token Consolidation

Experimental, opt-in. This is a zero-fee swap of existing Mint Notes. It
does not authorize issuance, retire value or change treasury roles.

[Privacy and trust across mint-assisted operations](MINT-NOTE-PRIVACY.md)

## Contract

Discover `clear_token_consolidate` on `GET /v1/info`. In mode `on`, send
`POST /v1/token/consolidate` over HTTPS with `Content-Type: application/json`
and a private `Idempotency-Key` of 32 random bytes encoded as 64 lowercase
hex characters. Use a new independent key for each operation. Illustrative
placeholders follow.

```json
{"tokens":["cashuB…75","cashuB…100"]}
```

```json
{"mint":"https://mint.example","unit":"cmu-…","keyset_id":"…","amount":175,"token":"cashuB…175"}
```

Use 2–32 ordinary bearer tokens from the same mint, canonical CMU and
active keyset. The entire body is limited to 65,536 bytes and 128 input
proofs, with a total up to 2,147,483,647 units and at most 128 outputs.
The mint recomposes denominations, including repeated largest notes where
required. Duplicate or overlapping proofs, invalid signatures, conditional
inputs, spent notes and mixed identities reject the batch atomically.
The transaction commits the spent inputs, swap audit and encrypted replay
receipt together. The mint sees the secrets on both sides.

## Recovery and rollout

1. Persist the ordered tokens and retry key securely before transmission.
   Reserve the inputs against concurrent use. Suppress request, header and
   response logging throughout the path.
2. Check the returned identity, proof totals and amount against the reserved
   inputs. Replace the entire group atomically. A replay returns the same
   token, even if it has since been spent. Never credit it twice.
3. After a timeout, 429 or 503, retry with the identical list and key
   within 86,400 seconds. A changed list with a live key returns 409.
   Hold uncertain outcomes for reconciliation after expiry. A bad request
   (400, 413 or 415) cannot establish the fate of any earlier attempt.
4. Leave `CLEAR_TOKEN_CONSOLIDATE=off` until the existing
   [receipt installation](MINT-ASSISTED-TOKEN-REFRESH.md) has been verified.
   SQLite initializes its optional table on activation. PostgreSQL reuses
   `clear_refresh.receipts` with the existing runtime grants. No additional
   schema is needed. Upgrade all replicas before enabling. The public
   endpoint has separate limits of four simultaneous exchanges per process,
   60 new receipts per minute and 10,000 active receipts per ledger.
5. To withdraw, set `drain` on all replicas for at least 24 hours after
   the last accepted exchange. Only matching active receipts replay.
   Then set `off`. Keep refresh and split settings independent.

The [funding quote proposal](GATEWAY-FUNDING-QUOTES.md) describes how
Clear402 could expose this operation to a harness.
