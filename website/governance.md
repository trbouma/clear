---
title: How Clear Is Governed
description: How currency authorities, mint operators, and treasurers share responsibility in Clear.
---

# How Clear Is Governed

A Clear currency belongs to the organization or community that defines it. The
software keeps proofs valid and prevents double spending, but it does not get
to appoint the people who control the currency.

Clear separates that responsibility into three roles: one establishes the
rules, one operates the infrastructure, and one carries out routine treasury
decisions.

<div class="clear-grid" markdown>

<article class="clear-card" markdown>

### Currency root authority

Establishes the currency and appoints its treasurers. It approves infrequent
governance changes using an offline or hardware-protected root key.

</article>

<article class="clear-card" markdown>

### Mint operator

Runs Clear, protects its database, maintains relay connections, installs
approved policies, and keeps the service available. Operating the server does
not confer authority to issue Mint Notes.

</article>

<article class="clear-card" markdown>

### Treasurers

Authorize routine Mint Note issuance, redemption, and retirement within the
limits of the active policy. A policy can require one treasurer or approval
from several.

</article>

</div>

## How a keyset is created

A treasurer may receive a bounded, normally single-use permission to create a
keyset. The treasurer signs the request, but the mint generates the random
keyset secret internally and keeps it in operational custody. Authorizing a
keyset does not disclose its signing secret to the treasurer.

The mint records who authorized the keyset, encrypts its secret at rest, and
publishes only the public denomination keys and resulting CMU. Removing a
treasurer prevents future authorizations but does not invalidate previously
created keysets or circulating Mint Notes.

A keyset secret moves only during an explicitly authorized migration. It is
encrypted directly to the destination mint or designated custodian rather than
being exposed as an ordinary CLI result.

## Before treasurers are enabled

The root commissions the mint before delegating routine authority. Using
`clear-root`, it exercises the same keyset, issuance, swap, proof-state,
retirement, wallet, ledger, and audit paths that treasurer requests will use.

A successful verification creates durable readiness evidence but does not
silently enable treasurers. The root must separately open the treasury gate.
Critical schema, storage, signer, restore, reconciliation, or routing changes
invalidate readiness and require another verification.

This ensures that appointing a treasurer and operating a proven mint are two
separate requirements. Read more in
[Commissioning a Mint](root-commissioning.md).

## Why separate the roles?

Each role carries a different kind of responsibility.

- The **root authority** decides who is trusted to act.
- The **mint operator** keeps the infrastructure working.
- The **treasurers** make day-to-day supply decisions.
- The **mint** verifies those decisions and issues Mint Notes by signing blinded
  Cashu outputs.

Compromising an ordinary treasurer should not allow someone to appoint new
treasurers. Running the mint should not let an operator rewrite the currency's
governance. The root key should not be exposed to a continuously running
internet service.

One person can fill more than one role in a small organization. Clear still
uses separate keys for each role, making it possible to divide responsibilities
later without creating a new currency.

## How issuance works

An authorized treasurer uses the separately installable Clear Treasury CLI to
request an issuance:

1. The Treasury CLI creates new note secrets and blinded outputs locally.
2. The treasurer signs an authorization naming the CMU, amount, purpose, policy
   version, and exact issuance request.
3. Clear confirms that the signer is an authorized treasurer and that the
   request satisfies the current policy.
4. The mint signs the blinded outputs and records the supply change.
5. The Treasury CLI unblinds the response and returns a Cashu token containing
   the issued Mint Notes.

The treasurer’s private key stays with the treasurer. In this flow the CLI
keeps the new Mint Note secrets hidden from Clear during issuance. The mint
sees them when the notes are presented for exchange or redemption.
[Mint-assisted exchanges](mint-note-privacy.md) also expose the replacement
secrets to Clear.

## Mint clusters

The same keyset and CMU may be served by a **mint cluster**, allowing an
authorized treasurer to issue through different mint instances. The treasurer
selects the proposed members under the active policy, and each mint operator
approves its instance's participation.

The signed cluster configuration tells every member which other mints it must
consult before accepting a note. Members require strongly consistent issuance,
authorization, and spent-note state. A mint-to-mint reserve-and-commit protocol
can coordinate that decision when the instances do not share one database.
Periodic synchronization is useful for recovery but cannot prevent two mints
from accepting the same note at the same time.

Independent mint instances must use independent keysets and therefore distinct
CMUs. A shared operator, treasurer, name, or governance root does not merge
their balances.

```text
Root authority appoints treasurers
                 |
                 v
Treasurer signs an issuance request
                 |
                 v
Clear verifies policy and signs blinded outputs
                 |
                 v
Treasury CLI returns a transferable token
```

## Changing a treasurer

Treasurer replacement should be easy to perform correctly, but difficult to do
accidentally. Clear uses a deliberate policy-change process:

1. Prepare a successor policy containing the replacement public key.
2. Confirm that the new treasurer controls the corresponding private key.
3. Have the currency root authority sign the policy as a Nostr event.
4. Install the signed event on the mint and restart Clear.
5. Confirm the new policy version and event ID.

The mint operator can install a policy but cannot forge the root authority's
signature. Once activated, the old treasurer key loses authority immediately.
Earlier completed transactions remain verifiable under the historical policy.

## Local policy, optional transparency

The complete signed policy is installed locally, preserved in the currency
ledger, and backed up. Clear never activates a policy merely because it appears
on a relay.

An organization may publish a policy commitment or public service record so
others can verify which policy is active. It may also mirror the complete
policy to a private relay or Spurline instance for continuity. Publishing the
treasurer list and its detailed scopes remains an explicit organizational
choice.

## What a holder should know

Before accepting a Clear currency, a holder should be able to identify:

- the organization or community standing behind it;
- its exact Clear Mint Unit, such as `cmu-<keyset-id>`;
- the logical mint, its authorized service endpoints, and issuing keyset;
- the policy describing what the Mint Notes represent; and
- any limits on use, retirement, conversion, or expiry.

Two programs may both display `CMU`, but their complete CMU identifiers and
logical mints remain separate promises with separate governance and risk.
Clear never combines them into one balance.

This separation is less novel than it may first appear. Read
[Old Function, New Tools](policy-briefs/old-function-new-tools.md) for the connection to
ancient administrative records, corporate treasury, and Boards of Internal
Economy.

!!! note "Designed first, implemented carefully"
    This page describes Clear's target governance model. The current prototype
    still uses a simpler single-operator authorization mechanism. Signed policy
    events, the Treasury CLI, and multi-party approvals are planned milestones,
    not production-ready features.
