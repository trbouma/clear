---
title: Mint-Assisted Payment Requests
description: How Taskwell can receive Inference Credits through Clear402 using a QR code and a Clear mint.
---

# Mint-Assisted Payment Requests

[Who creates the Mint Notes, and what can the mint see?](mint-note-privacy.md)

**Experimental mint feature · Off by default**

Clear can now create a payment request, receive existing credits and
return a fresh token to the requester. Taskwell uses this option through the Clear402
Funding Gateway for Clear Brazil Inference Credits. Other credit types
can still use Taskwell’s own payment inbox.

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

For this top-up Taskwell displays a QR code and collects a token without
running a messaging inbox or contacting the mint directly. Clear402 handles
the funding calls. The same approach could serve a
prepaid device or a checkout terminal.

The trade-off is trust. The mint and a gateway that handles the token
can see and spend it. Wallets can continue to
[receive transfers directly](payment-requests.md).

[Read the pilot API and operating limits on GitHub](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-PAYMENT-REQUESTS.md)
