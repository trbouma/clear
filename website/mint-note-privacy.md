# Who creates the Mint Notes?

**A full wallet can keep the secrets of new Mint Notes private from Clear. A service that asks Clear to prepare a spendable token trusts the mint with those secrets.** Both approaches use the same credits. The difference is who does the work.

## One credit from a display to a phone

Imagine a SmartThing display with 123 Inference Credits. It wants to give a visitor one credit. The display asks Clear to [split its token](token-splitting.md). It keeps 122 credits and sends the one-credit token to OakGate.

**At the display.** The visitor gets only the one credit. Clear prepared both tokens, so it could recognize the giveaway when someone presents it later. A copy of that token could also be spent before the visitor accepts it.

**At the wallet.** When OakGate accepts the credit, its Acorn wallet exchanges the incoming Mint Note for a new one. Clear sees the giveaway come back and marks it spent. The wallet chooses a fresh secret and hides it while Clear signs. Only the wallet completes the new Mint Note.

**At the next purchase.** Clear can check that the new Mint Note is genuine and unspent. The signature alone does not tell Clear that the note came from the display. The original giveaway is still part of the earlier exchange. A rare amount, a small program or the timing could still provide clues.

## What does the mint learn?

| When you ask Clear to… | What Clear can see |
| --- | --- |
| [Refresh a token](token-refresh.md) | The original Mint Notes and their replacements. A sender’s old copy stops working once the exchange succeeds. |
| [Split a token](token-splitting.md) | Which notes went into the payment and which went into the change. |
| [Combine tokens](token-consolidation.md) | Which holdings were brought together and the resulting Mint Notes. |
| [Receive a payment](mint-assisted-payment-requests.md) | The request, incoming payment and replacement token delivered to the application. |

This makes it possible to connect exchanges if the mint keeps the relevant information. It does **not** give the mint a live view of every handoff. Two people can pass a token directly without telling Clear. A Mint Note alone does not identify its holder.

## Choosing where to place trust

A small device can store a token and let Clear handle the rest. That can be a useful choice for a limited allowance. For example, Taskwell can [collect Inference Credits through Clear402](mint-assisted-payment-requests.md). Both the gateway and the mint handle spendable tokens. Anyone who keeps a usable copy could try to spend it first.

For a balance you want to keep, use a wallet that exchanges incoming notes for new ones using its own secrets. Simply importing, displaying or re-encoding the token leaves the same notes in circulation. Wait for the wallet to confirm the exchange.

With hosted OakGate, the wallet runs on OakGate’s server. You trust that service with your Mint Notes. A wallet running on your own device can keep the same work under your control.

[Read the technical privacy note](https://github.com/trbouma/clear/blob/main/docs/MINT-NOTE-PRIVACY.md) · [How the protocol works](protocol-model.md)
