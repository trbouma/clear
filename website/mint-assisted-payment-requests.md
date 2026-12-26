---
title: Mint-Assisted Payment Requests
description: How Taskwell could receive Inference Credits through Clear402 using a QR code and a Clear mint.
---

# Mint-Assisted Payment Requests

**Experimental mint feature · Off by default**

Clear can now create a payment request, receive existing credits and
return a fresh token to the requester. The Taskwell example below shows
how a future Clear402 integration could use it. Taskwell still operates
its own payment inbox today.

Imagine you have 75 Inference Credits in Taskwell and want another 100
for upcoming assignments. You select **Top Up**, scan the QR code with
OakGate and confirm the transfer. When it settles, your balance reads
**175 Inference Credits**.

Taskwell already offers QR top-ups. The proposed change is who does the
work behind the screen. Clear would receive the credits, and Taskwell
would use Clear402 for both funding and buying inference.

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

An application could display a QR code and collect a token without running
a messaging inbox or connecting directly to each mint. Clear402 would
handle those API calls for Taskwell. The same approach could serve a
prepaid device or a checkout terminal.

The trade-off is trust. The mint and a gateway that handles the token
can see and spend it. Wallets can continue to
[receive transfers directly](payment-requests.md).

[Read the pilot API and operating limits on GitHub](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-PAYMENT-REQUESTS.md)
