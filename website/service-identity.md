---
title: Who operates this mint?
description: How Clear Brazil’s operator signed a public statement that anyone can check.
---

# Who operates this mint?

Imagine a community group deciding whether to accept Clear Brazil credits.
A member asks, **“How do we know the person listed on the website agreed to
run this mint?”** A website owner can type anyone’s name. Clear Brazil lets
the group check a statement signed by the operator.

## Two identities, three signatures

A mint has its own public identifier, called an **npub**. Its operator has
another. Think of them as the public signatures of an organization and the
person responsible for running a service.

1. **The mint asks.** Clear Brazil signs a request naming the proposed operator.
2. **The operator accepts.** On their own computer, the operator signs a
   statement tied to that exact request. Their private key stays there.
3. **The mint confirms.** Clear Brazil signs a public record linking the
   service to the operator’s acceptance.

On 21 December 2026, Clear Brazil completed this exchange with 2,000 credits
already outstanding. Those credits stayed in circulation. Holders had
nothing to update in their wallets.

## See it for yourself

Open [Clear Brazil’s public summary](https://brazil-mint.safebox.dev/v1/info)
and look under `service_identity`. The service state is `commissioned` and
the operator status is `verified`. The [three signed records](https://brazil-mint.safebox.dev/v1/service-identity)
are public, so an independent reviewer can check the mint’s claim.

Ask the operator for their public identifier through a channel you already
trust. Compare the **whole** identifier with the verified operator key.
A match connects that key to the service. You still need to decide whether
you trust the operator and who will honor the credits. The signatures say
nothing about reserves or redemption guarantees.

??? example "Check the signatures on your own computer"
    With Clear installed from source using Poetry, download the evidence
    and run the offline verifier. The service key below comes from the
    December milestone. Confirm it independently before relying on it.

    ```bash
    curl -fsS https://brazil-mint.safebox.dev/v1/service-identity -o evidence.json
    poetry run clear-attest verify evidence.json --service-npub npub1r3jukqht0xnuzs7lp80y3ggv04knhn0lqrxpn5w5zfgjkjxhdeuqu9sju3
    ```

    The operator key recorded at commissioning was
    `npub1q6mcr8tlr3l4gus3sfnw6772s7zae6hqncmw5wj27ejud5wcxf7q0nx7d5`. A saved copy records the relationship at that time.
    Fetch a fresh copy when checking for changes.

[Read the milestone and operator instructions](https://github.com/trbouma/clear/blob/main/docs/SERVICE-IDENTITY-AND-OPERATOR-ATTESTATION-MILESTONE-2026-12-21.md){ .md-button }

[How Clear checks that a mint is ready for operations](root-commissioning.md)
