# First Release Scope

Status: Accepted release boundary

## Release statement

The first Clear release is a single-operator mint host that can support
multiple independent keysets and CMUs on one authoritative deployment.

```text
One operator
└── one Clear deployment
    ├── Keyset A -> cmu-A -> isolated ledger A
    ├── Keyset B -> cmu-B -> isolated ledger B
    └── Keyset C -> cmu-C -> isolated ledger C
```

This is a developer or pilot release, not yet a production-grade or audited
financial service.

Treasurers are optional in this release. A mint may remain in single-operator
mode, where `clear-root` is the local treasury authority path. When treasurers
are configured, Clear uses a strict first-release invariant: one active
treasurer `npub` may control one or more CMUs, and one CMU has exactly one
active treasurer `npub`. The detailed model is defined in
[First-Release Treasurer and CMU Authority Model](FIRST-RELEASE-TREASURER-CMU-AUTHORITY-MODEL.md).

## Required capability

### Root commissioning and treasury gate

- Keep remote treasurer operations disabled after installation.
- Provide `clear-root verify` to exercise the shared keyset, issuance, swap,
  proof-state, retirement, wallet, accounting, and audit paths.
- Use a dedicated commissioning keyset and retire all test units before a run
  can succeed.
- Persist a versioned readiness record bound to the software, database schema,
  critical configuration, test results, and audit checkpoint.
- Require an explicit `clear-root treasury enable` after successful
  verification.
- Provide status and reasoned disable operations.
- Invalidate readiness after critical schema, storage, signer, restore,
  reconciliation, or routing changes.
- Reject treasurer requests while the gate is closed without consuming their
  authorization nonce or bounded grant.

The complete model is defined in
[Root Commissioning and Treasury Readiness](ROOT-COMMISSIONING-AND-TREASURY-READINESS-DESIGN.md).
The step-by-step first-release treasurer procedure is defined in
[Treasurer Onboarding Runbook](TREASURER-ONBOARDING-RUNBOOK.md).

### Canonical keyset and CMU identity

- Derive and expose the exact NUT-02 keyset ID.
- Form the protocol unit as `cmu-<keyset-id>`.
- Use canonical `cmu-<keyset-id>` identifiers consistently across code, APIs,
  databases, tests, and fixtures.
- Treat every keyset as a separate CMU and balance.

### Treasurer-authorized random keyset creation

- Let `clear-root` maintain a privileged bootstrap registry of treasurer
  public keys.
- Store only treasurer `npub` values. Treasurer `nsec` values must stay with
  treasurers and must never enter mint configuration, storage, logs, backups,
  or API requests.
- Bind each CMU to one active treasurer `npub` for the first release.
- Make `clear-root treasurer grant <npub>` the single-use operator action that
  sets up one keyset/CMU creation path for that treasurer.
- Reject overlapping unused grants for the same active treasurer `npub`.
- Require a valid signed request from an active treasurer before creation.
- Generate an independent random keyset secret inside the mint.
- Encrypt each keyset secret at rest and never return it through the API.
- Persist the signed request, consumed grant, keyset descriptor, CMU, friendly
  name, lifecycle status, and ledger binding atomically.
- Require explicit activation before Clear advertises the keyset, accounts for
  issuance, or accepts responsibility for redemption.
- Preserve the current master-derived keyset as a compatible legacy keyset.
- Rotate treasurer authority for an existing CMU by replacing the authorized
  `npub`, not by rotating the keyset or changing the CMU.
- Require `clear-root cmu rotate-treasurer` to include both `--old-npub` and
  `--new-npub`, and fail if `--old-npub` does not match the current CMU
  authority record.

For the first release, `clear-root` and the operator token manage the bootstrap
treasurer registry. Root-signed policy and remote HSM enforcement remain
separate hardening work unless they can be completed without destabilizing the
core multi-keyset model.

The safe sequence is:

```text
operator grants one keyset creation to treasurer
  -> treasurer consumes the grant with a signed CMU creation request
  -> mint generates and encrypts a random keyset secret
  -> grant is consumed and cannot create another keyset
  -> Clear creates or verifies its bound ledger
  -> issuance begins through Clear's recorded workflow
```

### Isolated authoritative state

- Give each keyset/CMU its own SQLite ledger initially.
- Bind every ledger to its exact keyset ID and CMU.
- Scope quotes, signed outputs, spent-proof nullifiers, retirement, and audit
  accounting to that keyset.
- Refuse startup when configuration and persisted ledger identity disagree.
- Never aggregate balances or supply totals across CMUs as though they were one
  currency.

### Protocol routing

- Return all active keysets from `/v1/keys` and `/v1/keysets`.
- Resolve `/v1/keys/{keyset_id}` to exactly one configured keyset.
- Route a mint quote by exact CMU.
- Route issuance by the quote's bound keyset.
- Route swap, state-check, redemption, and retirement operations by exact
  keyset ID.
- Reject mixed-keyset inputs and outputs unless a later explicit exchange
  protocol is invoked.

### Operator and holder visibility

- Show the complete CMU, keyset ID, friendly name, and active status.
- Provide supply summaries per CMU.
- Support public listing controls that hide an active CMU from the mint home
  page without disabling direct CMU/keyset lookup or treasury operations.
- Allow the mint operator to list or unlist any hosted CMU through
  `clear-root`, and allow a treasurer to list or unlist only CMUs they control
  through signed `clear-treasury` requests.
- Put whole-unit lifecycle operations under `clear-root cmu`, including
  `suspend`, `resume`, `redemption-only`, and `retire`.
- Keep top-level `clear-root retire` scoped to presented Mint Notes, amounts,
  tokens, or proofs.
- Make operator actions auditable and idempotent.
- Keep *Mint Note* as the holder-facing term and *Cashu proof* as the technical
  data-structure term.

### CMU transfer requests

- Implement the Clear profile of Cashu NUT-18 without changing its wire format.
- Put the exact `cmu-<keyset-id>` in the request unit field.
- Use a strict mint list containing the accepted Clear endpoint.
- Provide bounded, reusable request and payload codecs for wallet integration.
- Validate request ID, CMU, proof keyset IDs, mint, amount, input fees, and
  single-use state before finalization.
- Treat the transfer as pending until the receiver refreshes the proofs.

## Minimum verification

The release test suite should demonstrate:

1. stable standard keyset-ID and CMU derivation;
2. discovery of two or more configured keysets;
3. independent issuance, swap, state check, redemption, and retirement for
   each CMU;
4. rejection of cross-CMU proofs and outputs;
5. isolation of spent-proof state and supply accounting;
6. idempotent issuance and rejection of reused blinded outputs;
7. atomic rejection of concurrent double-spend attempts;
8. correct restart and ledger-identity validation;
9. operator authentication and secret redaction; and
10. commissioning failure leaves treasury operations disabled;
11. successful verification followed by explicit treasury enablement;
12. readiness invalidation after a critical configuration change;
13. interoperability with Acorn or another wallet that supports custom units;
    and
14. NUT-18 request and payment-payload round trips for an exact CMU.

## Operational release work

The prioritized operating model and production-hardening backlog are defined
in [Clear DevOps Recommendations](CLEAR-DEVOPS-RECOMMENDATIONS.md).

- Document installation, configuration, keyset enrollment, backup, restore,
  rotation, suspension, and incident recovery.
- Add explicit database schema versioning and migrations.
- Define secure file permissions and secret-loading guidance.
- Add structured logs without bearer secrets, keyset secrets, or operator
  tokens.
- Bound request sizes, apply rate limits, and document TLS/reverse-proxy
  requirements.
- Build and install the package from a clean environment.
- Run unit, concurrency, restart, API, and live wallet interoperability tests.
- Clearly label the release experimental and unaudited.

## Explicitly deferred

Prioritize the existing-protocol wallet pilot before adding another
cryptographic suite. The rationale, current identity discrepancy, and
conditions for revisiting BLS are recorded in
[Existing Protocol First: BLS12-381 Considerations](EXISTING-PROTOCOL-FIRST-AND-BLS-CONSIDERATIONS.md).

The first release does not include:

- BLS12-381 keysets or Nutroot spending authorization;
- mint clusters;
- mint-to-mint nullifier reservation or spent-state synchronization;
- issuance of one CMU across independently operating databases;
- switching mint operators by exporting circulation state from one mint and
  importing it into another;
- quorum or partition handling;
- automatic exchange between CMUs;
- proof- or keyset-enforced expiration;
- administrative revocation of unpresented bearer notes;
- implicit equivalence across keyset rotation; or
- production claims before independent security review.

These are candidates for a later release after the single-deployment,
multi-keyset model is stable. The first release still keeps treasurer
authority, CMU identity, mint operation, and circulation accounting separated
so a future migration ceremony can be added without redefining those roles.

## Definition of done

The first release is ready when one operator can safely configure at least two
keysets, expose both through one Clear service, independently issue and redeem
their Mint Notes, restart without identity drift, complete root commissioning,
explicitly enable treasury operations, and demonstrate that no operation can
accidentally combine or double-spend across their CMUs.
