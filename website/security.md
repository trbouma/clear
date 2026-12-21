---
title: Security
description: Clear's current trust and security boundary.
---

# Security

Clear is experimental software and has not been audited.

[Public service and privileged management](service-and-management.md)
explains which operations a wallet, treasurer or administrator can perform.
Clear separates these interfaces today. Both services still receive
sensitive credentials and share storage in the standalone deployment.

## Keyset control

Clear supports a master-secret-derived keyset and independently generated
keysets whose secrets are encrypted in mint custody. Protect the master
secret, the key-encryption material and all processes able to use them.
Someone who controls issuing keys could create valid Mint Notes outside
the ledger. A treasurer can authorize creation of a CMU without receiving
its issuing secret.

Treasurer authority and keyset custody are separate responsibilities. The
treasurer `nsec` authorizes bounded actions for a CMU. The mint operator is
responsible for the keyset secret, the key-encryption material, backups, and
any runtime environment that can decrypt or use the signing material. Rotating a
treasurer `npub` changes who may authorize future actions; changing a keyset
secret creates a different keyset and therefore a different CMU.

The mint uses signing material locally. Operators authenticate to
privileged endpoints with a separate token. Delegated treasurers sign
instructions with their own keys. The canonical protocol unit is
`cmu-<keyset-id>`, using the exact NUT-02 keyset ID.

The human-readable currency name and abbreviation `CMU` are not trusted as
identifiers. Keyset rotation creates a new CMU rather than silently continuing
the old balance.

## Operator control

The local operator path can authorize issuance and retire presented
Mint Notes. By default it requires a loopback connection and a bearer
token. Run `clear-root` in the `clear-operator` container. Protect access
to Docker, rotate the token after suspected exposure and keep it out
of browser applications. The token cannot identify the individual
operator. Keep named access records in the host environment.

See [How Clear Is Governed](governance.md) for the intended division of
authority and the [technical access controls](https://github.com/trbouma/clear/blob/main/docs/PUBLIC-SERVICE-AND-PRIVILEGED-MANAGEMENT-PLANES.md)
for the current limits.

## Commissioning control

Delegated CMU creation and quote authorization require successful root
verification and explicit treasury enablement. The verification record
is bound to critical software, schema, configuration, key storage, and audit
state. Changes that invalidate those assumptions close the treasury gate.

Root verification uses the same treasury action layer as treasurer requests.
A privileged shortcut would not prove that the delegated workflow is safe to
operate. Commissioning adds operational evidence; it does not replace an
independent audit or guarantee the issuer's real-world promises.

## Database control

The SQLite or PostgreSQL ledger contains quote state, spent-proof nullifiers, and the
supply audit log. Loss or rollback can permit double spending or make supply
reporting incorrect. Backups must preserve transaction order and rollback
protection.

The same keyset may be served by a mint cluster only when its members share or
synchronously coordinate issuance, authorization-consumption, and spent-proof
state. Independent databases using the same keyset can accept the same proof
more than once. Eventual replication alone is not an adequate double-spend
boundary. A mint must fail closed when the members required by the active
cluster policy cannot participate in the reservation decision.

## Policy control

Cryptographic validity does not establish that an issuer followed its budget,
delivered promised goods, or will recognize a Mint Note later. Applications
should show the issuing mint, complete CMU, and applicable policy prominently.

## Current limitations

- no HSM or remote-signer integration;
- no signed policy documents;
- no key rotation or migration workflow;
- no proof-of-liabilities publication;
- no operator roles or multi-party approval;
- no rate limiting; and
- no cross-currency swaps.
