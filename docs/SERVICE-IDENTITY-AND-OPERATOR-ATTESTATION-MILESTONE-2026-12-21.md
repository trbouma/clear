# Service Identity and Operator Attestation

**Milestone · 21 December 2026 · Clear Brazil**

Clear Brazil was already serving wallets when its operator signed a public
statement accepting responsibility for running the mint. Anyone with the
public evidence and the expected service key can now check that relationship
offline. The operator signed on a Mac. Only the public attestation went back
to the VM.

## What changed on Clear Brazil

The independent service moved from `bootstrapped` through
`commissioning-pending` to `commissioned`. The [public summary](https://brazil-mint.safebox.dev/v1/info)
reported a verified operator. The original CMU `cmu-0021d2d6267eec95` and
keyset stayed the same. Before and after commissioning, Clear reported
2,000 issued, zero retired and 2,000 outstanding. Operational verification
remained current and treasury operations stayed enabled.

The signed records below identify this specific commissioning. The service
key is distinct from the operator key and from the keys that sign Mint Notes.

| Public identity | Nostr public key |
| --- | --- |
| Clear Brazil service | `npub1r3jukqht0xnuzs7lp80y3ggv04knhn0lqrxpn5w5zfgjkjxhdeuqu9sju3` |
| Operator | `npub1q6mcr8tlr3l4gus3sfnw6772s7zae6hqncmw5wj27ejud5wcxf7q0nx7d5` |

| Record | Signer | Event ID |
| --- | --- | --- |
| Request (kind 78) | Service | `4d11b91a6b61f54dcff6720def869ad7d9fb4a26164393ffdf0c822727516ebc` |
| Attestation (kind 30078) | Operator | `86539b9c5398f6d5fc8ca930af154a25f88305e7944c987355087b2d0311bb99` |
| Descriptor (kind 30078) | Service | `2e231d5cd9640b98ef2ffc610b7721fb3d2d1994bde0cc999049a525d6fae0ca` |

The original signing used a one-off local procedure. The reusable
`clear-attest` command was added afterwards. Its verifier checked the public
Brazil records, and a disposable mint accepted a newly signed event in tests.
No second Brazil commissioning was needed.

## Verify the milestone without signing anything

From a Clear checkout with `poetry install` completed, fetch the public
document and check it locally. Only the download needs network access.

```bash
curl -fsS https://brazil-mint.safebox.dev/v1/service-identity -o evidence.json
poetry run clear-attest verify evidence.json --service-npub npub1r3jukqht0xnuzs7lp80y3ggv04knhn0lqrxpn5w5zfgjkjxhdeuqu9sju3
```

Compare the printed operator and event IDs with the record above. For a
trust decision, independently confirm both public keys. The verifier checks
the signatures, references and identity summary. A saved document can show
a historical relationship after the request expires. It cannot establish
that the relationship is still current or that a named person owns a key.

## Repeat the process on a new independent mint

1. **On the mint host**, confirm the service npub with the installation
   record and `docker compose exec clear-operator clear-root info`. Set
   `OPERATOR_NPUB` to the intended operator’s public key. Creating a request
   makes that key public and replaces any pending request. A request alone
   does not show acceptance.

    ```bash
    docker compose exec -T clear-operator clear-root service request "$OPERATOR_NPUB" > request.json
    ```

2. **On the operator’s trusted computer**, install Clear with `poetry install`.
   Copy over only `request.json`. Set `SERVICE_NPUB` from the trusted
   installation record independently of the request. The CLI also accepts
   the raw request event or a pending public identity response.

    ```bash
    poetry run clear-attest review request.json --service-npub "$SERVICE_NPUB"
    poetry run clear-attest sign request.json --service-npub "$SERVICE_NPUB" --output attestation.json
    ```

    Check both keys, the request ID and UTC expiry before typing `SIGN`.
    Enter the operator nsec only at the hidden terminal prompt. Keep it off
    the VM and out of command arguments, environment variables and files.
    The signer verifies the event locally and creates a new public JSON
    file with owner-only permissions. It refuses to overwrite a file.
    If the request expired or was replaced, review a fresh request.

3. **On the mint host**, transfer back only `attestation.json` and submit
   it through the privileged operator container.

    ```bash
    docker compose exec -T clear-operator clear-root service commission < attestation.json
    docker compose exec clear-operator clear-root service verify
    ```

4. **From a separate machine**, fetch the new mint’s `/v1/service-identity`
   and repeat the offline verification with its own expected service npub.
   Compare the operator key and attestation ID to the local signing result.
   Publishing to a relay is optional and separate.

## Authority boundaries

This statement identifies who operates the service. It grants no authority
to issue credits, appoint a treasurer or change a CMU. Operational readiness
(`clear-root verify`) and enabling treasury operations are separate decisions.
Keep the root authority configuration unchanged for this procedure.
Mainstay-managed installations use `mainstay-local service commission clear`.
