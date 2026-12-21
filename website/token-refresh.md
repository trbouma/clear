# Mint-Assisted Token Refresh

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
**Mint-assisted refresh is a proposal.** It would let a simple program
send one token and receive another without running wallet software.
The program would still need to protect the token and keep a private
recovery secret in case the connection drops during the exchange.

[Read the design proposal](https://github.com/trbouma/clear/blob/main/docs/MINT-ASSISTED-TOKEN-REFRESH.md)
· [Explore walletless funded agents](https://trbouma.github.io/clear402/milestone-006/)
