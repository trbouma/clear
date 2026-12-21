---
title: Clear Mint Clustering and High Availability
description: How several Clear servers could keep one community mint available while making sure a Mint Note can only be spent once.
---

# Clear Mint Clustering and High Availability

A grocery store is accepting food credits on a busy Saturday. A customer
pays with a 10-credit Mint Note. Just as the mint confirms the exchange,
the server handling the checkout goes offline. The cashier sees a timeout.

**Can another server finish the job without charging the customer twice?**

That is the problem a Clear mint cluster would address. The design is
proposed for a future release. Clear has tested parts of it with PostgreSQL.

## One mint, several counters

Imagine two clerks at separate counters. Each can serve a customer.
Before either accepts a Mint Note, both must consult the same record
and have a way to mark it spent in one indivisible step.

| At the counter | Inside Clear |
| --- | --- |
| A customer joins the next available line. | A load balancer directs the wallet to an available Clear server. |
| Both clerks consult the same book. | The servers share one authoritative PostgreSQL ledger. |
| Two people present copies of the same note. | Only one exchange can succeed. The ledger rejects the second spend. |
| A clerk goes off duty. | Another server could handle new requests at the same web address. |

The ledger records issuance and which notes have been spent. People
hold their Mint Notes in their own wallets. Adding a server gives the
community another way to reach the same mint. It creates no additional
credits and gives no one new authority to issue them.

## What happened to the 10 credits?

A timeout leaves two possibilities. If the exchange completed, the mint
has already marked the old note spent and recorded the signatures for
the replacement notes. A compatible wallet that saved the details of its
request can [recover those signatures](api.md#restoring-a-lost-response).
If the exchange never reached the ledger, the original note may still
be available. The wallet needs to check the outcome before trying again.

This is why the cashier should treat a missing reply as **pending**.
Asking the customer to pay again could turn a lost reply into a second
purchase.

## What if the ledger itself goes offline?

A standby database could take over once the operator establishes that
it has every confirmed transaction and the former database can no longer
accept changes. If that cannot be established, the mint should pause
new transactions. Two disconnected copies could each accept the same note.

A standby also needs a separate backup. If someone accidentally removes
important records, the standby may copy the mistake.

## What Clear has demonstrated

Clear’s PostgreSQL tests use two copies of the application sharing one
database. When both try to spend the same note, only one succeeds. A
fresh copy can recover the successful exchange’s signatures. Repeating
the same issuance request also returns the original result without
issuing extra credits.

The next step would be to run the test across separate servers, interrupt
connections and demonstrate safe recovery when the main database fails.
Until those trials succeed, communities should plan for interruptions.
Adding servers may improve availability, but each financial update still
waits its turn to write to the ledger.

[Read the technical design](https://github.com/trbouma/clear/blob/main/docs/CLEAR-MINT-CLUSTERING-AND-HIGH-AVAILABILITY.md) ·
[Check project status](project-status.md) ·
[Explore standalone deployment](deployment.md)
