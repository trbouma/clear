# Existing Protocol First: BLS12-381 Considerations

Date: 2026-12-05

Status: Accepted sequencing decision. BLS12-381 and Nutroot implementation
remain deferred; this note does not authorize a cryptographic migration.

## Decision

Prioritize a repeatable Clear pilot using the existing secp256k1 Cashu
protocol and an independent compatible wallet. Complete issuance, receipt,
transfer, refresh, and policy-defined redemption and retirement before
introducing another cryptographic suite.

Clear's contribution is explicit treasurer-authorized issuance, isolated
organization-defined CMUs, and policy-defined redemption. Demonstrating those
capabilities does not require BLS12-381. Clear remains developer/pilot software,
not an audited production service.

This decision supplements the [first-release scope](FIRST-RELEASE-SCOPE.md).
It does not remove its required NUT-18 transfer-request work or imply that
Clear implements every mandatory Cashu NUT. The `clear` issuance method and
custom CMU support still require explicit wallet integration.

## Evidence and current implementation

The protocol review on 2026-12-05 distinguished published specifications from
proposals:

- Published [NUT-00](https://github.com/cashubtc/nuts/blob/main/00.md) still
  specifies secp256k1 and additive blinding.
- Open [NUTs PR #443](https://github.com/cashubtc/nuts/pull/443) supersedes
  #371 and proposes v3 keysets with version byte `02`, combining BLS12-381
  signatures with Nutroot spending authorization.
- [cashu-ts migration documentation](https://github.com/cashubtc/cashu-ts/blob/main/migration-5.0.0.md)
  describes v3 support. The referenced
  [Nutshell PR #999](https://github.com/cashubtc/nutshell/pull/999) was closed
  on 2026-11-19, rather than shown as merged. Implementation work is useful
  evidence, but does not establish a finalized standard or released
  interoperability.

These are dated observations. Recheck upstream status and pin exact revisions
before any future experiment.

Clear currently uses Stroma's secp256k1 point operations in
[`crypto.py`](../src/clear/crypto.py), with blinding and unblinding in
[`treasury.py`](../src/clear/treasury.py). Its
[`token codec`](../src/clear/tokens.py) emits `cashuB` and accepts `cashuA`
and `cashuB`, but still requires 33-byte proof signatures. TokenV4 encoding
support is not BLS support. Keyset reconstruction and proof-state handling
also assume the existing cryptography.

## Why defer BLS

BLS offers useful capabilities. The proposal permits public signature
verification through pairings without a separate DLEQ proof, and specifies
batch verification. Its G1 signatures and blinded messages are 48 bytes;
G2 mint public keys are 96 bytes. Blinding and unblinding use multiplication
and its inverse. See the
[proposed NUT-00](https://github.com/cashubtc/nuts/blob/taproot-secrets/00.md).

Those benefits do not establish that a Mint Note is unspent, remove trust in
the issuer, or supply federation and shared spent-state coordination.
Threshold mint operation would require a separate design.

The proposal's scope also extends beyond BLS arithmetic. Nutroot uses a
secp256k1 public key as the proof secret and requires spending authorization.
Wallets must retain the corresponding spending information and construct
valid witnesses. A curve-only implementation would not implement the full
proposed protocol. See
[proposed NUT-10](https://github.com/cashubtc/nuts/blob/taproot-secrets/10.md).

| Consideration | Consequence for Clear |
| --- | --- |
| New cryptography | Add a vetted implementation, exact hash-to-curve rules, subgroup and identity-point checks, and independent vectors. |
| Different wallet mechanics | Implement version-aware blinding, verification, spending-key custody, witnesses, and recovery. |
| Encoding and discovery | Handle new point sizes and spending information; reject unsupported keyset versions clearly. |
| Persistence and restart | Reconstruct each keyset with its original suite and derivation rules. |
| State and accounting | Preserve atomic spent-state updates, CMU isolation, and correct lookup-point derivation. |
| Evolving specification | Budget for changes to formats, derivation, authorization, and interoperability tests. |

A cryptographic demonstration is bounded research work. Interoperable Clear
support is a substantial engineering effort, with wallet integration and
specification stability as major uncertainties. It is not an immediate
dependency of the pilot.

## Delivery priorities

1. Complete the wallet loop with Acorn/Safebox or another independent wallet:
   authorize issuance, receive Mint Notes, transfer to another holder,
   refresh at the responsible mint, and retire presented notes under policy.
2. Demonstrate multiple CMUs with separate balances and accounting, exact
   issuer/keyset selection, and rejection of mixed-CMU operations.
3. Exercise interrupted transfers, lost responses, retries, concurrent
   double-spend attempts, restarts, and recovery. Keep pending transfers
   distinct from confirmed receipt; do not require a second charge merely
   because a response was lost.
4. Resolve the identity discrepancy below before more integrations depend
   on an ambiguous rule.
5. Complete the accepted NUT-18 profile on that foundation. Consider NUT-24
   HTTP 402 acceptance afterward as a separate application integration.

The next milestone is a documented, repeatable pilot using disposable value
and an independent wallet. Existing tests and codec round trips alone do not
establish that milestone. Record the exact software versions, exercised
flows, failure/recovery results, and remaining limitations.

## Unresolved CMU identity discrepancy

The accepted scope specifies `cmu-<keyset-id>`. Current `Keyset` code forms
the unit from a `00...` public-key fingerprint and separately derives a full
`01...` keyset ID whose preimage includes that unit. These are different
identifiers; the unit suffix must not be assumed to equal every proof's ID.

Resolve this through an explicit compatibility and identity decision. In
particular, simply substituting the full ID into the unit would introduce a
circular derivation if the ID continues to commit to that same unit. Document
the intended mapping and test it across discovery, wallet selection, tokens,
and persisted state. Do not rename existing CMUs, regenerate keys, or
invalidate circulating Mint Notes as an incidental cleanup.

## Conditions for revisiting BLS

Reopen the implementation decision when a concrete Clear requirement
justifies it and an explicit compatibility target can be selected. Useful
evidence includes:

- a stable specification or deliberately pinned experimental revision;
- an independent wallet implementation with matching test vectors;
- a demonstrated need for public verification, batch verification, or the
  proposed spending-authorization model;
- a working existing-protocol pilot and documented recovery behavior; and
- time for dependency review, adversarial tests, performance measurement,
  migration design, and appropriate security review.

If reopened, start with disposable, separately enabled experimental keysets.
Preserve existing keysets and CMUs exactly; new cryptographic keysets must
not imply automatic currency equivalence. Keep treasurer authorization,
operator authority, holder spending authorization, and mint key custody
distinct.

Version-aware interfaces may be introduced when they solve a current problem.
Do not turn speculative cryptographic abstraction into another prerequisite
for completing the pilot. Any future implementation must verify legacy
compatibility, isolation, restart/recovery, and independent-wallet operation
before enabling broader issuance.

## Related decisions

- [First-release treasurer and CMU authority](FIRST-RELEASE-TREASURER-CMU-AUTHORITY-MODEL.md)
- [CMU transfer requests](CMU-PAYMENT-REQUEST-DESIGN.md)
- [Transferability, acceptance, and authority](CMU-TRANSFERABILITY-ACCEPTANCE-AND-AUTHORITY.md)
- [Root commissioning and treasury readiness](ROOT-COMMISSIONING-AND-TREASURY-READINESS-DESIGN.md)
- [Cashu decoupled treasury model](CASHU-DECOUPLED-TREASURY-MINT-MODEL.md)
