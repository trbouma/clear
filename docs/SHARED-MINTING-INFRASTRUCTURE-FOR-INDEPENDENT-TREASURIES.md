# Clear — Shared Minting Infrastructure for Independent Treasuries

*Coming full circle from shared cash dispensing to shared digital minting*

## The nearest machine

Imagine standing outside a bank on a Saturday evening. You need cash. The
machine in front of you works perfectly, but you bank across town. Why
should that matter?

In 1984, Canadian financial institutions came together to tackle that
problem. Their work on **Shared Cash Dispensing** gave rise to Interac.
A customer could use a participating institution's automated banking machine
(ABM, often called an ATM) to withdraw cash from an account held elsewhere.
The machine could serve another bank's customer while the account stayed
with the customer's own institution. [Interac's history](https://www.interac.ca/en/company/about/our-history/)
and its [account of the original cooperative venture](https://www.interac.ca/en/content/news/interac-association-and-acxsys-corporation-join-to-form-interac-corp/)
describe that founding purpose.

What stands out to me is the decision about **what to share**. Institutions
could cooperate on the expensive, everyday work of providing access while
keeping their relationships with their own customers.

Clear brings that idea back to the other end of the transaction. Suppose
a school foundation, a food cooperative and a computing centre each want to
issue credits. Why should each of them have to run a mint?

## From the cash machine to the mint

The comparison has a limit. A shared ATM dispenses a common currency
against existing accounts. A shared Clear mint can issue **different units**
under different authorities. A school credit and a computing credit can
sit side by side in a wallet without either organization agreeing to honour
the other's commitments.

| Question | Shared cash dispensing | Shared minting with Clear |
| --- | --- | --- |
| What can participants share? | Access to cash through a network of machines | A service for issuing, exchanging and retiring digital notes |
| What stays with each institution? | The customer account and banking relationship | The definition of its unit, issuance decisions and redemption commitments |
| What does the holder receive? | Cash withdrawn from an account | Digital bearer notes in a particular issuer's unit |

This is an analogy about cooperation. Clear is an experimental Cashu mint
operated by one host. Sharing a deployment establishes neither a network of
interconnected mints nor a clearing agreement among issuers.

## Follow 100 credits

Consider a school foundation that promises to supply stationery in exchange
for its credits. A local computing centre uses the same Clear deployment to
issue credits for processing time. Each organization appoints a treasurer.

1. **Issue.** The foundation's treasurer authorizes 100 school credits.
   The mint verifies that authority and issues digital Mint Notes. The
   foundation distributes all 100 to families. No Lightning invoice or
   cash deposit is required by the issuance protocol.
2. **Accept.** A family offers 15 credits to a print shop for printing
   a school project. The shop agrees because it can use stationery from
   the foundation. Its wallet exchanges the received notes at the mint for
   fresh ones. The original notes can no longer be spent.
3. **Circulate.** The foundation still has 100 credits outstanding. The
   shop can hold its 15 or offer them to someone else. The mint never
   needed to know what the family printed.
4. **Redeem and retire.** The shop presents its 15 credits to the
   foundation and receives stationery under the published terms. The
   treasurer retires the returned notes. The foundation now has 85 credits
   outstanding. The computing centre's supply has stayed the same throughout.

The distinction between a swap and retirement matters. A swap replaces
notes while preserving the outstanding value. Retirement reduces that
value. The mint can verify retirement. Evidence that the shop actually
received its stationery comes from the people involved.

Even the computing centre could choose to accept school credits. That
decision would leave them denominated in school credits. It would establish
neither a conversion rate nor an obligation for anyone else to accept them.

## Where responsibility sits

| Participant | Decision or responsibility |
| --- | --- |
| Issuer | Defines the unit, publishes its terms and stands behind the commitment. |
| Treasurer | Authorizes issuance and manages outstanding supply and retirement under the issuer's policy. |
| Mint operator | Runs the service, protects mint signing keys, administers access and maintains reliable records and recovery. |
| Holder | Keeps the Mint Notes in a wallet and decides where to offer them. |
| Acceptor | Decides which issuer's credits to take, how many to ask for and what to provide in return. |

These are roles. A small organization may fill several of them. Clear also
supports a single operator using the root unit. The shared model becomes
useful when independent treasurers need the same operational service.

### What the software keeps separate

Each Clear Mint Unit (CMU) has a distinct keyset. Wallets must preserve the
mint and canonical unit identity even when two programs use the same display
name. Each treasurer-managed CMU has one active treasurer. A treasurer can
manage several CMUs and signs requests with a private key kept on the
treasurer's side. Changing the authorized treasurer preserves the unit's
identity and outstanding notes.

Holders keep Cashu proofs in wallets. The mint checks authority, signs
blinded outputs, prevents reuse of spent proofs and accounts for supply by
unit. Its records can answer how many notes were issued or retired in a
given unit. They cannot establish whether an issuer has enough supplies on
hand to honour every outstanding credit.

Sharing a mint also shares operational risk. An outage can disrupt all
hosted programs. The operator controls the mint's infrastructure and signing
keys. A pilot should make the operator's recovery responsibilities and each
issuer's redemption and dispute procedures clear to participants.

## Coming full circle

The early promise of shared cash dispensing was easy to understand at the
street corner. You could use the machine in front of you and keep your own
bank. I see the same opportunity today for a community treasurer. You can
use a mint someone else operates and keep responsibility for the credits
you issue.

That is the original intent worth carrying forward. **Share the machinery.
Keep the commitments distinct.**

## Further reading

- [First release scope](FIRST-RELEASE-SCOPE.md)
- [Treasurer and CMU authority model](FIRST-RELEASE-TREASURER-CMU-AUTHORITY-MODEL.md)
- [Treasurer onboarding runbook](TREASURER-ONBOARDING-RUNBOOK.md)
- [Cashu and the treasury mint model](CASHU-DECOUPLED-TREASURY-MINT-MODEL.md)
