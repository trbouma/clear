# Funding quotes through Clear402

**Pilot and longer-term design.** Taskwell supports gateway QR funding for
Clear Brazil Inference Credits. Other credits can use the direct Stroma
receiver. The payment SDK still refreshes inference change at the mint.
Moving every operation behind Clear402 remains a design goal.

See [Mint-Assisted Payment Requests](MINT-ASSISTED-PAYMENT-REQUESTS.md)
for the implemented flow and [Mint Note privacy](MINT-NOTE-PRIVACY.md)
for what the mint and gateway can observe.

## A payment request for 100 existing credits

Use the Lightning mint quote interaction pattern. Separate a public
request to pay from private authority to collect the result.

1. Taskwell saves a private recovery key, asks Clear402 for a funding
   quote for a selected credit identity and amount, and shows the returned
   QR. Clear402 routes to an allowlisted mint. Clear binds the quote to
   mint, CMU, keyset, amount, expiry and a private claim capability.
   The QR contains no claim secret. Creating a quote is idempotent.
2. OakGate scans the QR and pays with existing Mint Notes. A receiver
   operated for Clear can support today's Nostr delivery. A future direct
   wallet submission could avoid the relay. Neither requires Taskwell to
   run Stroma, maintain a relay inbox or hold a Nostr key for funding.
3. Clear validates the exact payment and atomically swaps the notes,
   stores an encrypted recoverable replacement and marks the quote paid.
   A relay message alone never establishes payment. Reject late, duplicate,
   wrong-unit and wrong-amount payments before consuming notes. Make
   errors recoverable by the payer, including for asynchronous delivery.
4. Taskwell polls Clear402 for status and privately claims one token.
   Status and QR identifiers alone must never disclose bearer value.
   A retry after a lost reply returns the same token. Taskwell stores it
   exactly once by quote ID before acknowledging delivery. Unclaimed paid
   quotes require durable recovery independent of unpaid quote expiry.
5. For a combined claim, Taskwell reserves its existing 75 before step 4
   and includes that token with the claim. Clear402 asks Clear to combine
   the 75 and 100 and returns one token worth 175. A plain claim is possible
   when the existing token exceeds limits. Never change the claim after
   an uncertain response.

## Keep supply and authority separate

A transfer of existing credits has zero net issuance. Do not mark an
existing treasury mint quote authorized merely because an event arrived.
A sale of **new** credits against an external payment is a separate product
requiring treasury authorization, verified settlement and exactly-once
issuance under that treasury's policy. Leave the current
`/v1/mint/quote/clear` and `/v1/mint/clear` contracts intact.

## Gateway boundary and cutover

Expose credit discovery, quote creation, status, claim, token refresh and
consolidation through Clear402. Preserve end-to-end retry bindings and
never accept caller-selected upstream URLs. The gateway can spend plaintext
tokens it forwards. Document that trust and protect receipts, private keys
and logs. Keep token custody in Taskwell between requests.

Before retiring direct paths, test claim theft via public identifiers,
simultaneous payments, expiry races, replay after crashes at each boundary,
and paid quotes awaiting delivery. Define retention, payer recovery and
who operates the receiver before rollout. Drain existing QR requests and
in-flight SDK refresh journals on their original routes. Remove Stroma
only after outstanding deliveries reconcile. Sign-in remains independent.
