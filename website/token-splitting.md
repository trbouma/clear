---
description: How a small device could set aside one credit to give away while keeping the rest of its allowance private.
---

# Mint-Assisted Token Splitting

[Who creates the Mint Notes, and what can the mint see?](mint-note-privacy.md)

**How do you give someone one credit when your only token is worth 123?**

Imagine a community centre with a small electronic display. Every few
minutes it shows a new conversation. A visitor can take one Inference
Credit home to try an AI service on their own phone.

The display needs change, much like a cashier opening a till. A participating Clear mint can
exchange the Mint Notes in its original token for two separate tokens.

| Before | After | Who can use it? |
| --- | --- | --- |
| 123 credits in one token | 122 credits in change | The display keeps these for later. |
| | 1 credit ready to give away | The visitor receives only this token. |

The original token stops working. **There are still 123 credits in total.**
The organization that issued them owes exactly as much as it did before.
The display can make change before anyone arrives. If nobody collects the
credit, it still belongs to the display.

## What makes this useful?

The proposed display could give the visitor a token over Bluetooth without sharing its
remaining balance or asking the visitor to open an account with the display.
The phone needs a connection to the mint to secure the credit in its wallet.
A copied token can only be spent once.

## What does the holder have to trust?

Here the mint prepares both tokens and could keep a copy. A wallet that
creates its own private Mint Notes gives the holder more privacy. The
simpler approach is intended for small devices whose owners trust the mint.

!!! note "Available to test"
    [Token splitting](api.md#mint-assisted-token-splitting) is experimental and off by default.
    A mint can enable it independently of [token refresh](token-refresh.md).
    The display giveaway is still a proposal. Splitting prepares the two
    tokens. The device must arrange delivery separately.

[See how SmartThing would manage a float](https://smartthing.safebox.dev/milestone-003/) ·
[Read the technical guide](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-SPLITTING.md)
