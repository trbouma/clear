# Mint-Assisted Token Consolidation

[Who creates the Mint Notes, and what can the mint see?](mint-note-privacy.md)

A device has 75 Inference Credits left. Someone adds another 100. With
consolidation the device can keep **one token worth 175 credits**. The mint
exchanges both tokens together. No new credits enter circulation.

The replacement can contain several Mint Notes, all in one transferable
token. Both originals are spent. If a note was already spent or belongs to
a different credit program, the whole exchange fails and the mint leaves
the remaining notes untouched.

## When to use it

Use [refresh](token-refresh.md) for a single incoming token, consolidation
to bring several together, and [splitting](token-splitting.md) to set aside
an exact payment. A service may limit the amount it accepts. A large balance
can still need splitting before a small purchase.

## Who can see the value?

This experimental feature is off by default. The mint handles the original
and replacement tokens and can link them. A gateway forwarding these tokens
would also be able to spend them. Wallets that need to keep the new secrets
private can continue to prepare their own blinded swaps.

If a connection drops, recover the original exchange using its private
retry key within 24 hours. Keep the inputs and key secure until the new
token is saved. Never spend both the old and replacement tokens.
