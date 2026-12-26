# Mint-Assisted Token Refresh

[Who creates the Mint Notes, and what can the mint see?](mint-note-privacy.md)

**What if the person who gave you change kept a copy?**

Imagine giving a software assistant ten Inference Credits. It spends one
on an answer and receives a digital token worth nine. The assistant is
finished for the day. Who can spend the remaining nine tomorrow?

Anyone with a copy could try. Saving the token in a secure place protects
the assistant’s copy. It does nothing to erase a copy the payment service
may already have.

## Exchange nine for nine

The assistant could ask the issuing mint to exchange the nine credits for
fresh [Mint Notes](mint-notes.md). Once the exchange succeeds, every copy
of the old token is useless. The assistant still has **nine credits** and
the issuer owes exactly as much as before.

There’s a catch. If the payment service spends the old token first, the
mint cannot give the assistant those credits back. Waiting until the end
of the day leaves more time for that to happen.

## Who do you trust with the change?

| Choice | Who could have a copy? |
| --- | --- |
| Keep the change as received | The service that made change could still spend it. |
| Ask the mint for a fresh token | The service’s old copy stops working. The mint sees the fresh token and could keep a copy. |
| Refresh on your own device | A wallet or small local program keeps the new spending secrets on your device while the mint approves the exchange. |

For a short session with a trusted service, an assistant might reuse
change immediately. Before switching services or putting credits away,
it might refresh. If the service is unfamiliar, refresh as soon as change
arrives and keep the amount handed over small. A refresh cannot force a
service to return change in the first place.

## What works today?

Compatible wallets can already exchange Mint Notes through Clear.
Clear also offers **experimental mint-assisted refresh**. Each mint
operator decides whether to enable it. It is off by default.

A simple program can send one token and get another without running a
wallet. Before sending, it must save the original token and a separate
private recovery secret. If the connection drops, the program has 24
hours to retrieve the same replacement. That deadline applies only to
recovery. It does not shorten the life of the credits.

[How to use the refresh API](api.md#mint-assisted-token-refresh)

[Read the design and operating guide](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-REFRESH.md)
· [Explore walletless funded agents](https://trbouma.github.io/clear402/milestone-006/)

Want to set aside part of the balance? Explore the [token splitting guide](token-splitting.md).
