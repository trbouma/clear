# Clear Mint Clustering and High Availability

**Design proposal · December 2026 · Deferred beyond the first release**

One logical mint can have several application servers if every server
uses the same authoritative ledger for each financial decision. The first
topology to evaluate is a pool of interchangeable public Clear processes
behind one mint URL, backed by one writable PostgreSQL primary.

[Visitor overview](../website/mint-clustering.md) · [Release scope](FIRST-RELEASE-SCOPE.md#explicitly-deferred) · [Operational guidance](CLEAR-DEVOPS-RECOMMENDATIONS.md#high-availability)

## What exists today

- [Standalone Compose](../docker-compose.yaml) separates public and
  privileged access. The operator service has wider permissions and must
  stay outside the public pool. These two services do not provide redundant
  public capacity. SQLite remains the standalone default.
- With PostgreSQL, [Clear’s storage adapter](../src/clear/postgres.py)
  takes the same transaction-scoped advisory lock for every ledger writer.
  A competing writer waits or times out. A process-local lock would leave
  other processes free to make conflicting decisions.
- [PostgreSQL tests](../tests/test_postgres.py) exercise two application
  objects against one database. Competing spends of one proof produce
  one success, and a fresh application can restore the winning signatures.
  Identical issuance retries return the same signatures and consume the
  quote once. Conflicting requests cannot both exhaust the same quote.
- These tests cover shared ledger behavior. They do not exercise separate
  hosts, a load balancer, a network partition or database promotion.
  [First-release scope](FIRST-RELEASE-SCOPE.md#explicitly-deferred)
  explicitly defers clusters.

## Proposed deployment

```text
Wallets ── one public mint URL ── redundant load balancing
                                    │             │
                              Clear public A  Clear public B
                                    │             │
                                    └──────┬──────┘
Private operator API ──────────────────────┤
                                           ▼
                               One writable PostgreSQL primary
                                           │
                                 Synchronous replication
                                           ▼
                                Standby in another failure domain
```

A wallet can keep using the same URL during application maintenance.
A single instance can be drained, upgraded and checked before it receives
traffic again. A database switchover is a separate operation with a
different risk. Adding a web server does nothing to recover a lost ledger.

Each admitted process must agree on the mint service identity, canonical
URL, schema, authority configuration and exact CMU keysets. One logical
mint can serve several treasuries. Each CMU keeps its own issuance limits,
accounting and policy. An endpoint change preserves identity only when
the authoritative state and original keys remain intact. A different
issuance keyset creates a different CMU.

Start with one operator-controlled deployment. Keep an approved inventory
of instances and revoke access when removing a node. Independently
operated mints with separate ledgers would need a different coordination
protocol. Copying a database or keyset between them does not provide it.

## Financial guarantees

| Operation | Required outcome across every instance |
| --- | --- |
| Authorize and issue | Apply current treasury policy and readiness checks. Consume authorization once. Commit issuance, signed outputs and accounting together. |
| Swap | Exactly one competing spend can succeed. Commit the spent inputs, replacement signatures and audit entry together. |
| Retire Mint Notes | Record the spend and retirement once. Keep retirement of presented notes distinct from closing a CMU. |
| Change authority or policy | Enforce the committed change on every instance. Reject stale authority and previously consumed request nonces. |
| Recover a lost reply | Recover the original outcome without creating a second financial effect. Treat an uncertain commit as unresolved until reconciled. |

All decisions that authorize value must use the current writer. A standby
may serve explicitly stale reporting only when policy permits. No isolated
node may authorize a spend from cached state, a local SQLite file or a
replica that might be behind.

### A response lost after commit

Suppose A commits a swap and stops before returning its signatures. B
sees spent inputs. That fact alone cannot tell the wallet which swap won.

Today a wallet that retained its original blinded outputs can use
[NUT-09 restore](../website/api.md#restoring-a-lost-response) to recover
matching signatures. Clear also stores exact issuance results in
`issue_batches`. Neither behavior promises automatic replay of every POST.
A load balancer must not blindly retry financial requests.

For a future NUT-19 implementation, evaluate a durable request fingerprint
and recoverable response committed with the financial transaction. Scope
matches to the mint, operation, authorization context and exact request.
Define retention and protect sensitive responses. Keep treasury nonce
checks intact. Redis is optional for performance and must never decide
whether an operation committed.

## Responsibilities and failure policy

**Clear** owns transaction boundaries, currency isolation, authorization,
recovery semantics and compatibility across versions. Its current
`/health` route reports process status. A proposed readiness check must
also establish compatible schema, correct identity, usable signing access,
fresh policy and a connection to the authoritative writer. Test policy
changes against already-running nodes before allowing rolling upgrades.

**Operators** own redundant ingress, private database networking, bounded
connection budgets, monitoring, failover and restore rehearsals. Keep
privileged endpoints private. Give each node only the access it needs.
Protect mint signing material separately from backup data and keep
treasurer private keys with treasurers. Review secret distribution and
signing isolation before adding public hosts.

| Failure | Required response |
| --- | --- |
| Public node stops | Remove it from service. Route new work to a ready peer. Resolve interrupted operations before retrying. |
| Node loses the writer | Withdraw readiness and refuse financial writes. Other nodes may continue only with an authoritative writer. |
| Primary fails or becomes isolated | Fence the old primary so it cannot write, confirm the candidate contains all acknowledged commits, promote one eligible standby and reconnect clients. Otherwise pause. |
| Required synchronous standby is lost | Block affected commits until the required durability is restored. Avoid an automatic downgrade to asynchronous operation. |
| Data corruption or operator error | Isolate the mint and restore into a separate environment. Reconcile issuance, spent proofs, supply and audit records before reopening. |

Target zero loss of acknowledged financial transactions for the declared
failure scenarios. Configure synchronous commit and promotion eligibility
together. Synchronous replication alone cannot prevent two writers.
A backup older than the last spend could make spent notes appear valid
again. Maintain independent encrypted backups, continuous WAL archives
and tested recovery of the original key material. Measure recovery time
before promising a service level.

## How to qualify a pilot

Use disposable CMUs and two independent Clear processes on separate hosts
or containers. Keep production wallets and signing keys out of the trial.

1. Establish a single-process baseline. Repeat with two public processes
   behind the same URL. Measure throughput, tail latency, connection use,
   writer lock waits and timeouts. The current global writer lock limits
   write concurrency even when requests concern different CMUs.
2. Race identical and conflicting issuance requests, duplicate swaps and
   swap versus retirement through different nodes. Verify the winning
   response, spent state, audit entries and supply totals for each CMU.
3. Interrupt a request immediately before and after commit. Restart the
   application and recover through its peer. Verify that recovery adds
   no second debit, issuance or retirement.
4. Change treasury authorization and suspend a CMU while both nodes run.
   Check that stale nodes cannot issue. Reject a misconfigured node and
   test version compatibility before and after a rolling restart.
5. Isolate the primary, lose a standby and rehearse controlled promotion.
   Verify one writer, no acknowledged loss and continued rejection of
   spent notes after the old primary returns. Record downtime and all
   unresolved requests.
6. Restore independently from backup and archived WAL. Verify original
   keyset identities, reconcile the ledger, accept an unspent test note
   once and reject a spent one. Document the recovery point and time.

Publish results and the supported failure assumptions before describing
a deployment as highly available. Keep the current single-writer boundary
until measurements justify revisiting it.

## References

- [Clear mint data schema](CLEAR-MINT-DATA-SCHEMA.md)
- [Mint cluster vocabulary](MINT-NOTES-VOCABULARY.md)
- [Cashu NUT-19 cached responses](https://github.com/cashubtc/nuts/blob/main/19.md)
- [PostgreSQL synchronous replication](https://www.postgresql.org/docs/17/warm-standby.html#SYNCHRONOUS-REPLICATION)
- [PostgreSQL failover](https://www.postgresql.org/docs/17/warm-standby-failover.html)
