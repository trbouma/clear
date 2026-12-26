---
title: Mint-Assisted Payment Requests
description: Clear makes NUT-18 payment reception available as a service. Follow one Inference Credit from OakGate to a pocket-sized terminal.
---

# Mint-Assisted Payment Requests

**Clear makes NUT-18 payment reception available as a service.**

[NUT-18](https://github.com/cashubtc/nuts/blob/main/18.md) is Cashu’s
standard for payment requests. It tells a wallet how much to pay, which
credits to use and where to send them. Clear can handle the receiving
side for a device that has Wi-Fi and enough storage to keep a token.

The device does three things over HTTPS. **Ask for a payment request,
check whether it was paid and collect the credit.** Clear listens for
the payment and checks the Mint Notes on the device’s behalf.

*This experimental feature is off by default.*

## One inbox can serve many terminals

Imagine two stalls asking for one Inference Credit at the same time.
Both use Clear Brazil and both payments arrive in the same inbox.
**How does Clear know which stall to credit?**

Clear gives each stall a separate payment record, called a *quote*.
It uses the quote number as the payment reference on the standard
request. The customer’s wallet returns that number with the payment.
Clear can then match it to the right stall even when the amounts are
identical. Each terminal keeps its own collection secret.

## Follow one credit from OakGate to the Waveshare

1. **Ask for a credit.** The seller taps **Request 1 credit** on the
   Waveshare. The terminal saves a private collection secret and sends
   Clear a way to check it later.
2. **Get a reference.** Clear Brazil opens a quote for five minutes.
   It puts the quote number in the payment request and returns both to
   the terminal.
3. **Read the request.** The customer scans the QR code or chooses
   **Scan via Bluetooth** in OakGate. For Bluetooth, they compare the
   eight characters shown on both screens. Both options open the same
   request for review.
4. **Approve the payment.** OakGate sends the customer’s Mint Notes
   and the quote number together in an encrypted message. Nostr carries
   the message to Clear’s payment inbox through the Spurline relay.
5. **Match and settle.** Clear finds the quote by number. It checks
   that the right kind and amount of credit arrived and that the Mint
   Notes are genuine and unspent. It exchanges them for a fresh Mint
   Note worth one credit. The total in circulation stays the same.
6. **Collect and keep it.** The Waveshare checks with Clear over Wi-Fi.
   Once the quote is paid, the terminal uses its secret to collect the
   token containing the new Mint Note. It shows **Payment received**
   after saving and checking the token locally.

| What information matters? | What does it do? |
| --- | --- |
| Clear’s public payment address | Tells OakGate where to send the payment. |
| The public quote number | Tells Clear which request the payment answers. |
| The terminal’s private claim secret | Lets the terminal collect the proceeds for that quote. |

Someone who photographs the QR code can see the request. They cannot
collect the credit with that image alone. Keep the claim secret safe.
Anyone with the secret and quote number can retrieve the token.

!!! note "If the connection drops"
    **In transit** means Clear has detected a payment. Wait for **Payment
    received** before handing over goods. If the phone already sent the
    credit, let the terminal check the original quote. It can recover the
    same token without asking the customer to pay twice.

## What happened at the counter?

In the [Waveshare pilot](https://smartthing.safebox.dev/milestone-006/),
the first sale took the terminal from **zero credits to one**. Clear
Brazil recorded a one-credit claim. The terminal needed Wi-Fi but no
wallet app or Nostr inbox of its own.

Later, the seller used **Sweep Credits** to move two saved credits into
OakGate. That was a separate transfer. The seller chose when to move
the proceeds and which wallet would receive them.

## The same idea through a gateway

Taskwell uses the Clear402 Funding Gateway for Clear Brazil Inference
Credits. Clear402 makes the calls to the mint on Taskwell’s behalf.
Other credit types can still use Taskwell’s own payment inbox.

Imagine you have 75 Inference Credits in Taskwell and want another 100
for upcoming assignments. You select **Top Up**, scan the QR code with
OakGate and confirm the transfer. When it settles, your balance reads
**175 Inference Credits**.

## One top-up, three steps

| What you see | What happens behind the screen |
| --- | --- |
| **Scan to pay** | Taskwell asks Clear402 for a request. Clear prepares a single-use QR code for 100 Inference Credits from Clear Brazil. |
| **Payment in transit** | OakGate sends the credits in an encrypted message. Clear checks that they match the request and are still spendable. |
| **100 credits received** | Clear exchanges the incoming Mint Notes for a fresh token. Taskwell collects it through Clear402 and saves it once. |

The QR code lets someone **pay** the request. Taskwell keeps a separate
private credential to **collect** the result. If the connection drops
after payment, Taskwell can recover the same token without asking you
to pay again.

## Where did the 100 credits come from?

They came from the payer's OakGate wallet. The mint replaces the transferred
Mint Notes with an equal amount. The number of credits in circulation
stays the same. Only a separate treasury decision can authorize new issuance.

Taskwell can keep the 75-credit and 100-credit tokens separately or use
[consolidation](token-consolidation.md) to hold all 175 in one token.
Adding funds does not start an assignment.

## Why this matters for builders

The Waveshare calls Clear directly. Taskwell goes through Clear402.
Neither needs its own Nostr inbox. The customer can use the same OakGate
payment flow for both. OakGate only needs the public payment request
to send the credits. It never needs the seller’s collection secret.

The trade-off is trust. The mint and a gateway that handles the token
can see and spend it. Wallets can continue to
[receive transfers directly](payment-requests.md).

[Who creates the Mint Notes, and what can the mint see?](mint-note-privacy.md) ·
[Read the pilot API and operating limits on GitHub](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-PAYMENT-REQUESTS.md)
