# Mint Note privacy and mint-assisted operations

[Visitor overview](../website/mint-note-privacy.md) · [Mint Notes vocabulary](MINT-NOTES-VOCABULARY.md)

## Design decision

Keep wallet-managed blind swaps available independently of the optional mint-assisted APIs. Constrained clients may delegate proof creation, unblinding and token assembly to Clear. Describe that choice as a trust decision at each operation. A single application can use both approaches.

A **Mint Note** is a spendable Cashu proof. A token such as `cashuB` packages one or more proofs. Neither the encoding nor the presence of a wallet UI establishes who knows the spending secrets.

## Where the secrets are created

| Step | Wallet-managed issuance or swap | Mint-assisted exchange |
| --- | --- | --- |
| Prepare outputs | The wallet or Treasury CLI chooses fresh secrets and blinding factors. | Clear chooses the new secrets and blinding factors. |
| Sign | The mint receives blinded messages and returns blind signatures. | Clear performs the same signing work internally. |
| Complete proofs | The client unblinds the signatures and constructs spendable proofs. | Clear unblinds the signatures, constructs proofs and returns an assembled bearer token. |
| Later presentation | Clear sees the presented proof. The blind signature alone gives no direct link to the output it signed. | If Clear retained the output secrets or identifying values derived from them, it could recognize the same proofs later. |

For a standard `POST /v1/swap`, the mint sees **all input proofs** in both the verification and spent-state checks. Blinding protects the **new output secrets**. The mint also sees the credit identity, denominations, totals, number of inputs and outputs, and timing. Issuance additionally involves an authorized quote. In Clear’s treasury flow the Treasury CLI can know the initial proofs. A recipient can replace them using an independent wallet swap.

OakGate’s Clear receipt path uses Safebox-Acorn to swap incoming proofs and unblind the replacements on the wallet side. With hosted OakGate this happens on the service, outside the mint but also outside the holder’s phone. A self-operated wallet changes who controls that environment. A smaller client can obtain the same output privacy if it implements client-side blinding, unblinding and safe recovery.

## What each assisted operation reveals

| Operation | Additional linkage available to the mint |
| --- | --- |
| [Refresh](MINT-ASSISTED-TOKEN-REFRESH.md) | The submitted proofs and the exact replacement proofs. Refresh invalidates the sender’s copies after success, while the mint sees the new bearer material. |
| [Split](MINT-ASSISTED-TOKEN-SPLITTING.md) | The source and both output groups, including which notes form the payment and which form the remainder. |
| [Consolidate](MINT-ASSISTED-TOKEN-CONSOLIDATION.md) | The association among previously separate inputs and the resulting proofs. This association does not establish common ownership. |
| [Receive and claim](MINT-ASSISTED-PAYMENT-REQUESTS.md) | The quote, incoming proofs and replacement token. The mint is the intended recipient of the encrypted payment message. A gateway handling the claim can see the returned token too. |

These operations exchange existing value within one mint, canonical CMU and keyset. They confer no issuance authority. They use ordinary bearer proofs, so someone retaining complete unspent proofs could race the holder. Keeping only a proof fingerprint may enable recognition without allowing spending.

For example, Taskwell can submit a 75-credit balance alongside a claim for 100 Clear Brazil Inference Credits. Clear402 can receive the 100-credit token and have Clear consolidate both into 175. The mint and gateway can associate the holdings. Only 100 is a new deposit. A subsequent blinded wallet swap can hide the next output secrets but cannot erase the earlier association.

## Limits and safeguards

- **Visibility is a capability, not evidence of surveillance.** Clear need not observe direct handoffs. Repeated assisted exchanges could form a history if outputs are recorded and later matched to inputs. A named account or real-world identity requires additional information.
- **Separate privacy from recovery.** Clear’s assisted operations use encrypted recovery records so an interrupted request can return the same result. Encryption at rest protects stored data. The running service still handles plaintext. A recovery deadline is not a guarantee that every record or backup was deleted.
- **Protect bearer material.** Keep tokens, proof secrets, private retry keys and claim credentials out of logs, analytics and URLs. Protect recovery databases, backups and keys. Limit the balance entrusted to a device or gateway.
- **Confirm the swap.** A proof-state check, copying a token, changing its encoding or replaying a claim creates no new secrets. Recover an interrupted operation before attempting another spend. A successful wallet swap makes previous copies unusable, but cannot recover an input someone else already spent.
- **Account for metadata.** Distinctive amounts, sparse CMU activity, network addresses, timing and application records can still correlate payments. Blind signatures alone cannot guarantee anonymity.

## Implementation references

- [Clear Treasury CLI output preparation](../src/clear/treasury.py), [assisted exchange](../src/clear/refresh.py) and [payment receipt and claim](../src/clear/payments.py).
- [OakGate wallet operations](https://github.com/trbouma/oakgate/blob/main/app/wallets.py) and [Safebox-Acorn receipt handling](https://github.com/trbouma/safebox-acorn/blob/main/acorn/acorn.py).
- [Clear402 funding](https://github.com/trbouma/clear402/blob/main/clear402/funding.py) and [Taskwell gateway client](https://github.com/trbouma/taskwell/blob/main/hosted/gateway.py).
- Cashu [NUT-00](https://github.com/cashubtc/nuts/blob/main/00.md) and [NUT-03](https://github.com/cashubtc/nuts/blob/main/03.md) describe the roles of blinded messages, signatures, proofs and swaps. Clear’s assisted APIs are optional extensions.
