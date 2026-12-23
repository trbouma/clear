# Mint-Assisted Token Splitting

**23 December 2026 · Design proposal · No live split endpoint**

[Visitor overview](../website/token-splitting.md) · [Mint-Assisted Token Refresh](MINT-ASSISTED-TOKEN-REFRESH.md) · [SmartThing 003 — The Float](https://github.com/trbouma/smartthing/blob/main/docs/003-the-float.md)

## Make change before there is a recipient

A display holds a token worth 123 Inference Credits. It wants to give one
credit to a visitor whose phone has yet to arrive. Sending the original
token would expose all 123 credits. A split replaces it with two tokens.
The display can hand over the one-credit token while keeping the other 122
private. It can also prepare the pair while online and deliver later.

A Cashu token is a container for one or more Mint Notes. A client that
already has an exact subset of Cashu proofs can package those separately
if it can safely track and remove them from the original set. A wallet can
also prepare blinded outputs for the existing `POST /v1/swap` operation.
The proposed helper gives a token-only client a consistent way to obtain
fresh, disjoint outputs even when the input denominations do not fit.

| Operation | Who prepares the outputs? | What the caller receives |
| --- | --- | --- |
| Existing swap | Wallet or capable client | Blind signatures to unblind locally |
| Existing opt-in refresh | Clear | One fresh token for the full value |
| Proposed split | Clear | One payment token and one change token |

## Proposed contract

A separate, disabled-by-default Clear extension would advertise availability
and limits through `GET /v1/info`. Refresh support alone says nothing about
split support. Leave current refresh, swap and wallet clients unchanged.

The example below uses placeholders. Send one ordinary bearer token over
HTTPS to a configured, trusted mint. Pin the mint origin, canonical CMU
and full keyset independently of incoming data. Never follow redirects.

```http
POST /v1/token/split HTTP/1.1
Content-Type: application/json
Idempotency-Key: <fresh private 32-byte value encoded as 64 hex characters>

{"token":"cashuB<input>","amount":1}
```

A proposed successful response with `Cache-Control: no-store` would be

```json
{
  "mint": "https://brazil-mint.safebox.dev",
  "unit": "cmu-<canonical-unit-suffix>",
  "keyset_id": "<full-keyset-id>",
  "amount": 123,
  "payment": {"amount": 1, "token": "cashuB<payment>"},
  "change": {"amount": 122, "token": "cashuB<change>"}
}
```

The request amount selects the payment. The top-level response amount
reports the verified input total. **Payment** means available to hand over.
No recipient has been paid by the split itself.

## Value and authority

1. Bound token size, proof count, output count and total value. Accept a
   whole number strictly between zero and the verified total. For an exact
   handoff the holder can send the entire token. Do not create empty change.
2. Reuse refresh validation and swap eligibility. Resolve short identifiers
   unambiguously. Reject foreign, mixed, repeated, conditional, pending,
   spent or invalid proofs. A shared display name never establishes identity.
3. For a zero-fee pilot, decompose each side separately into supported
   denominations. Generate independent secrets for every output. Verify
   both sets against the same mint, CMU and keyset. No input or output
   proof may occur in either other set. Require **input = payment + change**.
4. Commit spent inputs, signed outputs, the swap audit and the encrypted
   two-token recovery result in one database transaction. Roll back all
   effects on failure. Issued, retired and outstanding totals stay unchanged.

No issuance grant, treasury secret or new liability is involved. The mint
has no knowledge of a display schedule, eligibility rule or AI service.
The holder decides when and to whom to give the payment token.

## Recover the pair together

Follow the [refresh recovery model](MINT-ASSISTED-TOKEN-REFRESH.md#a-lost-response-must-be-recoverable).
Before sending, the client durably locks the input and saves the exact
request and an independent retry secret. Bind the protected lookup to
the operation type, token and requested amount. A refresh key must never
retrieve a split result or vice versa.

- Check for an authenticated committed retry before rejecting spent inputs.
  An identical retry returns the original pair, even if one leg has since
  been spent. A changed request under the same key must fail.
- Serialize competing spends across instances. A different key cannot
  recover the winning pair. The original token alone grants no recovery.
- On timeout retry only the saved operation. Validate both token contents,
  amounts, identities and disjointness before atomically replacing the
  pending input with both outputs. Do not release either leg early or
  restore a previously delivered token from a late response.
- Publish a recovery window and support recovery-only draining. If the
  record expires while the outcome is uncertain, quarantine the input for
  reconciliation. Ordinary blind-signature restore cannot reconstruct the
  secrets of a mint-assisted split.

The mint can link and copy both outputs. Holders who need to keep their
new secrets private from the mint should use a locally blinded swap.
Exclude tokens and retry secrets from logs, traces and URLs. Protect
recovery records and backups as spendable value.

## Pilot acceptance checks

Demonstrate 123 → 1 + 122 and 2 → 1 + 1 with distinct proofs. Spend each
leg independently and reject the old input. Check unchanged CMU totals.
Reject zero, fractional, negative, exact, excess and mixed-unit requests.
Race split against refresh and ordinary swap on SQLite and PostgreSQL.
Simulate a crash before commit, a lost reply after commit and a client
restart after one leg has been delivered. Verify that no value is duplicated
or silently returned to spendable inventory. Start with one pair per call.
A batch of individually wrapped tokens is a separate design decision.
