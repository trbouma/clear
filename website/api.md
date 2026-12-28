---
title: API
description: Initial Cashu and operator endpoints exposed by Clear.
---

# API

!!! note "Two interfaces"
    The public service includes wallet operations and signed treasurer
    requests. Operator routes are available through the private service
    in the standard deployment. [How access works](service-and-management.md)

## Public service

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Clear service, keyset, and unit metadata |
| `GET` | `/health` | Process health |
| `GET` | `/v1/info` | Cashu mint capabilities |
| `GET` | `/v1/keys` | Active keyset and public keys |
| `GET` | `/v1/keys/{id}` | Public keys for one keyset |
| `GET` | `/v1/keysets` | Keyset metadata |
| `POST` | `/v1/mint/quote/clear` | Request an issuance quote |
| `GET` | `/v1/mint/quote/clear/{id}` | Read quote authorization and issuance totals |
| `POST` | `/v1/mint/clear` | Exchange an authorized quote for blind signatures |
| `POST` | `/v1/swap` | Atomically exchange proofs for new blind signatures |
| `POST` | `/v1/token/refresh` | Optional same-value exchange of one bearer token |
| `POST` | `/v1/restore` | Recover previously committed blind signatures (NUT-09) |
| `POST` | `/v1/checkstate` | Check whether proof secrets are unspent or spent |

The same listener accepts signed treasurer requests under `/v1/treasury/*`.
For example, `POST /v1/treasury/quotes/{quote_id}/authorize` requires a
valid signed instruction, authority for the unit and enabled treasury
operations. See [treasurer onboarding](treasurer-onboarding.md).

## Sharing Mint Notes with Bech32m

OakGate can share a Clear token as a single alphanumeric word starting
with `cashub1`. This makes the token easier to select in a message. The
word and its original `cashuB` token spend **the same Mint Notes**.
Keep both private. A valid checksum does not establish that a token is unspent.

Clear accepts either spelling in the existing JSON token fields for refresh,
split and consolidation. A list may mix formats, subject to the same mint,
CMU, keyset, duplicate proof and request size checks. Use bare tokens in HTTP
requests. For a Bech32m response on those operations or a payment claim, send
the optional header below.

```http
X-Clear-Token-Format: bech32m
```

The default is `cashuB`. The header applies to both payment and change in a
split. Keep the original request and recovery credentials. Changing only the
response format on a retry returns the same Mint Notes. Blinded issuance,
swaps and payment request codes keep their existing formats.

### Offline conversion

Use the hidden prompt or pipe a token on standard input. On macOS, these
commands copy the result without printing it to the terminal.

```sh
poetry run clear token-convert --to bech32m | pbcopy
poetry run clear token-convert --to cashuB | pbcopy
```

Use the first command for sharing with compatible wallets and the second
for standard Cashu applications. Each command takes a separate input.
Offline conversion needs complete keyset IDs. It does not contact a mint
or change the spent state. Legacy `cashuA` remains separate.

## Mint-Assisted Token Refresh

This optional [higher-trust exchange](token-refresh.md) is off by default.
Check `clear_token_refresh.mode` in `GET /v1/info` before sending funds.
Only `on` accepts new exchanges. In `drain`, clients can recover prior results.

Save the original token and a fresh private `Idempotency-Key` (32 random
bytes encoded as 64 lowercase hexadecimal characters) before sending.
Post `{"token":"cashuB…"}` as JSON to `/v1/token/refresh` at the trusted
HTTPS mint. Never follow redirects. Send at most 128 ordinary proofs
from one active CMU in a request of up to 65,536 bytes.

Check the returned `mint`, `unit`, `keyset_id`, `amount` and decoded
`token` against the expected mint and original value. Replace the token
atomically. On timeout, repeat the identical request with the same key
within 24 hours. Never spend a pending token elsewhere. Keep tokens and
keys out of logs. [Read the full contract and deployment instructions](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-REFRESH.md).

## Mint-Assisted Token Splitting

Check `clear_token_split.mode` in `GET /v1/info`. Only `on` accepts new
splits. This optional [mint-assisted operation](token-splitting.md) is
off by default. The mint sees both output tokens and could retain copies.

Persist the input token, payment amount and a fresh secret retry key before
contacting the trusted HTTPS mint. Use 32 random bytes encoded as 64 lowercase
hex characters. Keep the body and key out of logs. Never follow redirects.

```http
POST /v1/token/split HTTP/1.1
Content-Type: application/json
Idempotency-Key: <private-retry-key>

{"token":"cashuB<input>","amount":1}
```

For a 123-credit input the zero-fee response contains two separate tokens.

```json
{
  "mint": "https://mint.example",
  "unit": "cmu-<canonical-unit-suffix>",
  "keyset_id": "<full-keyset-id>",
  "amount": 123,
  "payment": {"amount": 1, "token": "cashuB<payment>"},
  "change": {"amount": 122, "token": "cashuB<change>"}
}
```

Use a positive integer **less than** the total. Check the advertised
limits and send only ordinary notes from one mint, CMU and keyset.
Decode both tokens and check their identities, distinct proofs and amounts
before saving both together. On a lost response retry the identical
operation with the same key within 24 hours. The same pair can be
recovered in `drain` mode. Replaying a receipt never restores spent value.

[Limits, errors and rollout instructions](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-SPLITTING.md)

## Restoring a lost response

If a wallet loses the response to issuance or a swap, it can request
the original blind signatures through [Cashu NUT-09](https://github.com/cashubtc/nuts/blob/main/09.md).
Check that `GET /v1/info` reports `nuts["9"].supported` before relying on it.

Send `POST /v1/restore` to the same mint with an `outputs` array of 1–256
original blinded messages. Include each compressed `B_` point in its original
hex encoding, the exact keyset `id` and the denomination `amount`. A wallet
that has lost the denomination may supply zero for this lookup only.

Clear returns parallel `outputs` and `signatures` arrays in request order.
The signature at each position belongs to the output at that position.
Both carry the stored amount and keyset ID. Unknown points, wrong keysets
and conflicting positive amounts are omitted. No matches produce two empty
arrays. Repeating a lookup never signs new value or marks a Mint Note spent.

Keep output secrets and blinding factors private and durable before sending
the original request. They are needed locally to recover usable proofs.
Check that every expected output matches exactly once, then unblind and
verify proof states with `/v1/checkstate`. A restored signature can belong
to an already spent Mint Note. Missing results do not establish that a
debit failed. Keep an uncertain operation pending and reconcile it before
attempting any further payment.

## Prototype operator boundary

The public listener omits `/v1/operator/*` entirely. By default the private
listener requires a loopback client and `Authorization: Bearer <CLEAR_OPERATOR_TOKEN>`
for these routes. Run `clear-root` in the `clear-operator` container.
The [technical note](https://github.com/trbouma/clear/blob/main/docs/PUBLIC-SERVICE-AND-PRIVILEGED-MANAGEMENT-PLANES.md)
describes the optional network allowlist and its limits.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/operator/quotes/{id}/authorize` | Authorize the full requested amount |
| `POST` | `/v1/operator/retire` | Validate and permanently retire proofs |
| `GET` | `/v1/operator/summary` | Read issued, retired, and outstanding supply |
| `GET` | `/v1/operator/metrics` | Read policy-aware CMU metrics and proof-state diagnostics |

`retire` is deliberately the generalized API term. It consumes presented Mint
Notes, marks their proofs spent, and records the amount as permanently removed
from circulation. Holder redemption is the normal reason for retirement, but
issuer policy may also associate retirement with expiration, revocation,
cancellation, or reconciliation. The current API accepts presented proofs and
an optional memo; it does not yet expose a structured retirement-reason field,
automatic expiration, or revocation of unpresented bearer notes.

Any current expiry date belongs to the issuer's external redemption policy. It
is not a proof attribute and is not enforced by the Clear API.

`metrics` reports per-CMU supply, quote pipeline, audit action, signed-output,
and spent-proof figures. Issued, retired, and outstanding supply are the
policy-aware totals. Proof-state figures are operational diagnostics: swaps
spend existing proofs and create replacement outputs without increasing issued
supply, so signed-output totals are not the same as economic issuance volume.
Pass `?keyset_id=<id>` to inspect one CMU.

The interactive OpenAPI description is available at `/docs` while the service
is running.

The current `/v1/info` response includes the canonical public `mint_url` and
Clear's public `service_identity` and `currency` metadata. `service_identity`
contains the mint-service `npub`, service type, management mode, and current
commissioning state; it never contains private key material. Currency metadata
contains the friendly name, display unit, keyset-bound protocol unit,
public-key fingerprint, and NUT-02 keyset ID. Applications should resolve
the friendly name from this metadata while retaining the logical mint,
complete protocol unit, and authenticated service endpoints as the balance
identity and routes. The privileged root CLI contacts the service through its
loopback API URL, but circulating tokens always use `mint_url`.

The protocol unit is `cmu-<keyset-id>` and is returned consistently by the
current API. Endpoint names and Cashu fields that use *proof* retain that
technical meaning: a Cashu proof is the encoded spendable representation of a
Mint Note.
