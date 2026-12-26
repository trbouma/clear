# Clear

**Clear means Credit-Liability Ecash: Authorized and Redeemable.** It is an
experimental Cashu mint for organization-defined Mint Notes. Clear keeps
Cashu's blinded issuance, transfer, swap, and double-spend protection while
decoupling those bearer-note mechanics from Bitcoin and Lightning settlement.
It replaces payment-triggered issuance and melt-to-payment redemption with
explicit treasurer-authorized issuance and policy-defined redemption and
retirement.

**Cashu is the protocol substrate; treasury policy is the institutional
authority.** Bitcoin, Lightning, bank payments, and other rails may fund or
settle a Clear program, but they do not have to define its unit or authorize
each minting event.

**Who creates the Mint Notes?** A wallet can keep new spending secrets
private from the mint by preparing blinded outputs and unblinding the
signatures itself. Clear’s optional mint-assisted services do that work
for constrained clients. The mint sees the resulting tokens and could
recognize their notes later. See [Mint Note privacy](docs/MINT-NOTE-PRIVACY.md)
and the [visitor overview](website/mint-note-privacy.md).

The name describes the complete relationship: a holder receives a credit, the
issuer recognizes a corresponding liability, ecash makes that value privately
transferable, issuance is authorized, and the resulting Mint Notes are
redeemable according to the issuer's published policy. Redeemable does not
necessarily mean convertible to money, bitcoin, or another CMU.

**Clear provides the issuance, circulation and redemption machinery.** The
organization defines what each transferable unit represents and the policy
under which it is issued, accepted, redeemed, or retired.

This is similar to older treasury functions. A corporate treasurer may
authorize issuance of ownership shares, debt claims, credits, vouchers, or
other instruments, while separate systems record and circulate those claims.
Clear plays the circulation-mechanics role for private bearer Mint Notes: it
checks authority, signs notes, tracks spent state, supports transfer and
retirement, and exposes supply evidence. The treasurer or issuer still defines
what the instrument means. Clear does not decide whether something is a share,
a security, a voucher, or a service credit, and it does not provide the legal,
governance, disclosure, or compliance rules that such instruments may require.

One Clear deployment can serve multiple independent treasuries. Each
treasurer-managed CMU has one active treasurer, identified by an `npub`.
A treasurer may manage more than one CMU. The treasurer's `nsec` never
enters the mint. Each unit retains its own identity, policy and supply
accounting on the shared service.

[Clear — Shared Minting Infrastructure for Independent Treasuries](docs/SHARED-MINTING-INFRASTRUCTURE-FOR-INDEPENDENT-TREASURIES.md)
traces this idea back to Interac's early shared cash dispensing model.

The root operator authority and the currency or treasury authority are
separate roles. The root operator authority can bootstrap and operate the mint
service, configure infrastructure, and grant a treasurer a bounded CMU creation
path. It is not a promise that a CMU is valuable, accepted, redeemable, or
properly issued. A treasurer, or the issuer the treasurer represents, is
responsible for the CMU's issuance policy, supply decisions, redemption terms,
and real-world obligations. The mint operator provides the service and custody
machinery; hosting a CMU must not be read as endorsing or guaranteeing that
CMU's policy.

For simplicity, a deployment also has a root CMU controlled by the operator.
That CMU can be issued, transferred, swapped, retired, and displayed like other
CMUs, but its primary purpose is to test the mint and prove operational
reliability before relying on treasurer-managed currencies. It is a bootstrap
and diagnostics instrument, not the normal home for a community's issuance
policy.

Clear is designed to work alongside Bitcoin- and Lightning-backed Cashu mints,
not replace them. A wallet can present sat-denominated funds from those mints as
one **Cash Balance**: general-purpose value that can be transferred broadly and
settled through the Bitcoin and Lightning networks. It can present
organization-defined credits as separate **Clear Balances**. These balances
hold **transferable units**: fungible units that can move between holders under
an issuer's policy. Each Clear balance has its own issuer and policy and is
typically intended for specified products, in-kind services, allowances, or
other limited-purpose uses rather than as a cash equivalent.

**Transferable unit** is the general product category. Each Clear keyset defines
a specific **Clear Mint Unit (CMU)** as Clear's implementation of that category.
The canonical target unit is bound to the exact NUT-02 keyset ID, for example
`cmu-00a1b2c3d4e5f6`. Wallets and applications must never add balances from
different logical mints or CMUs together. One logical mint may expose an
operator-approved **mint cluster** only when its instances synchronously
coordinate authoritative issuance and spent-note state. A friendly name is
presentation metadata, not the identity of a Clear Mint Unit. When configured,
the root operator authority npub is part of keyset derivation, so a new root
operator authority creates a new CMU.

Mint Note and CMU are the canonical documentation terms. *Cashu proof* remains
the implementation term for the structure encoding a spendable note. The
running service exposes canonical `cmu-<keyset-id>` units across its API,
tokens, database identity, and tests. See
[Mint Notes Vocabulary](docs/MINT-NOTES-VOCABULARY.md).

[Clear Mint Clustering and High Availability](docs/CLEAR-MINT-CLUSTERING-AND-HIGH-AVAILABILITY.md)
describes a proposed shared PostgreSQL deployment, its safety requirements
and the tests needed before a pilot. See also the
[visitor overview](website/mint-clustering.md).

[Mint-Assisted Token Refresh](docs/MINT-ASSISTED-TOKEN-REFRESH.md)
lets a small client exchange a bearer token directly at the mint.
This optional extension is disabled by default. See the [visitor overview](website/token-refresh.md).

[Mint-Assisted Token Splitting](docs/MINT-ASSISTED-TOKEN-SPLITTING.md)
exchanges one ordinary token for independent payment and change tokens.
It is experimental and disabled by default. `CLEAR_TOKEN_SPLIT` is independent
of `CLEAR_TOKEN_REFRESH`. Both use the same optional recovery table.
See the [visitor overview](website/token-splitting.md).

[Mint-Assisted Token Consolidation](docs/MINT-ASSISTED-TOKEN-CONSOLIDATION.md)
combines two or more compatible tokens into one fresh token of equal total
value. It uses the same optional recovery table and is independently
disabled by default. See the [visitor overview](website/token-consolidation.md)
and the [proposed funding quote flow](docs/GATEWAY-FUNDING-QUOTES.md).

[Mint-Assisted Payment Requests](docs/MINT-ASSISTED-PAYMENT-REQUESTS.md)
lets Clear receive existing credits and return a replacement token.
This pilot is disabled by default. Taskwell supports Clear Brazil Inference
Credit top-ups through the optional Clear402 Funding Gateway. See the
[100-credit example](website/mint-assisted-payment-requests.md).

## Current milestone

- Cashu-compatible key discovery, swap, and proof-state endpoints
- `clear` mint quotes authorized by an operator rather than a paid invoice
- operator-authorized Mint Note redemption and proof retirement
- atomic issuance, swap, retirement, and spent-proof accounting on SQLite
  (default) or opt-in PostgreSQL for separately provisioned mints
- privileged `clear-root` bootstrap, treasury issuance, exact export, send,
  and retirement
- canonical keyset-bound CMUs with wallet-facing aliases
- Safebox v1 `safebox.json` wallet discovery and private NIP-59 kind `7379` delivery
- signed service commissioning requests, operator attestations, and descriptors
- pending Clear transfer interoperability with Acorn and Safebox Web
- FastAPI service, Poetry entry point, tests, and MkDocs documentation

Clear is developer-stage software. It has not been security reviewed and must
not be used for financial value or critical organizational accounting.

## Run locally

```bash
poetry install --with dev,docs
export CLEAR_MASTER_SECRET="$(openssl rand -hex 32)"
export CLEAR_OPERATOR_TOKEN="$(openssl rand -hex 32)"
export CLEAR_MINT_SERVICE_NSEC="$(openssl rand -hex 32)"
export CLEAR_ROOT_AUTHORITY_NPUB="npub..."
poetry run clear --host 127.0.0.1 --port 3339 \
  --database ./data/clear.sqlite3 \
  --currency-name "Example Credits"
```

Then open [http://127.0.0.1:3339/](http://127.0.0.1:3339/),
`/health`, or `/docs`.

Read the full documentation with:

```bash
poetry run mkdocs serve
```

## Run with Docker

Create `.env` from `.env.example`, then set `CLEAR_MASTER_SECRET`,
`CLEAR_OPERATOR_TOKEN`, and `CLEAR_MINT_SERVICE_NSEC` to independently
generated secrets. `CLEAR_MINT_SERVICE_NSEC` may contain an `nsec` or a
32-byte hex private key. It supplies the mint's stable Nostr communication
identity and does not change the currency root, Cashu keysets, or treasurer
authority. `CLEAR_MINT_URL` must be the URL that wallets will use to reach the
mint; the loopback default is suitable only for local testing.

Compose publishes port `3339` on loopback by default through
`CLEAR_BIND_ADDRESS=127.0.0.1`. Select an explicit LAN, VPN, or reverse-proxy
interface only when another machine must reach the service, and constrain that
path with the corresponding firewall or network policy.

The Compose deployment runs two Clear listeners. The public `clear` service on
port `3339` starts with `--surface public`, so `/v1/operator/*` routes are not
registered on the service a reverse proxy should target. The internal
`clear-operator` service on port `3340` is for privileged `clear-root` work and
is not published to the host.

See [Public service and privileged management](docs/PUBLIC-SERVICE-AND-PRIVILEGED-MANAGEMENT-PLANES.md)
for route restrictions, host responsibilities and shared credential risks,
or read the [visitor overview](website/service-and-management.md).

Inside Docker, `clear-root` connects directly to
`CLEAR_ROOT_API_URL=http://127.0.0.1:3340`. The command rejects non-loopback
API URLs. The mint separately advertises
`CLEAR_MINT_URL`, and that public URL is encoded into issued and swapped tokens.
This keeps privileged root traffic on the container loopback interface without
leaking an internal address into a circulating token.

```bash
cp .env.example .env
# Set all three secrets in .env using independent `openssl rand -hex 32` values.
# Set CLEAR_DATA_DIR to your existing mint data directory (see below).
docker compose up --build --detach
docker compose ps
curl http://127.0.0.1:3339/health
```

On a standalone deployment host, update, rebuild, recreate, and health-check
Clear from its dedicated checkout with:

```bash
./refresh-containers.sh
```

The script requires a clean tracked tree, accepts only a fast-forward update,
validates Compose, and waits for the health check. A Clear instance managed by
Mainstay must instead be updated from its Mainstay deployment directory. See
the [standalone deployment guide](https://trbouma.github.io/clear/deployment/)
for the complete operating lifecycle.

With default SQLite storage, the mint database and privileged root wallet are stored in the host directory
selected by `CLEAR_DATA_DIR` in the ignored `.env` file. Both services bind that
same directory to `/app/data`. The setting is required, and Compose will not
create a missing directory. There is no fallback to an old Docker volume.

For the migrated Beelink deployment, set:

```dotenv
CLEAR_DATA_DIR=/mnt/lexar/clear
```

Verify `/mnt/lexar` is mounted before starting. Do not create an empty replacement
directory for an existing mint. Keep the original master secret and instance
settings. If upgrading from a named volume, stop both services and take a
consistent backup first; select or migrate the current data deliberately. Merely
changing this setting does not copy any data. Keep old copies until recovery is
verified; never overwrite a newer database with an older one.

For a brand-new mint only, create the chosen directory with ownership matching
the image's UID/GID 10001 before starting. Keep host-specific paths in `.env`,
not edits to Compose, so refreshes do not require stashing storage changes.

 The same image includes `clear-root`, which can be run in
the internal operator container with its injected operator environment:

```bash
docker compose exec clear-operator clear-root info
docker compose exec clear-operator clear-root issue 25 --memo "Docker lab issue"
docker compose exec clear-operator clear-root wallet balance
docker compose exec clear-operator clear-root summary
```

Clear reports the derived service `npub` at `/` and `/v1/info`, but never
reports its private key. It also reports the deterministic FIPS `fd00::/8`
IPv6 address derived from that `npub`; the address does not by itself indicate
that the mint is attached to or reachable through FIPS. On first configured
startup, the service `npub` is recorded beside the database. Later startup
fails if the service key is absent or derives a different `npub`. A database
created before service identities existed may adopt its first configured
identity once. The reported state is `bootstrapped` until a recognized operator
commissions the service identity. This operator relationship is separate from
the bootstrap/root-operator authority used for the mint's CMUs and keysets.

For an independent mint, follow the [Clear Brazil milestone and signing guide](docs/SERVICE-IDENTITY-AND-OPERATOR-ATTESTATION-MILESTONE-2026-12-21.md).
Create a request on the mint host using the intended operator’s public key.

```bash
docker compose exec -T clear-operator clear-root service request "$OPERATOR_NPUB" > request.json
```

On the trusted operator computer, run `poetry install` and copy over the
request. Set `SERVICE_NPUB` from a trusted installation record. Review the
identities before entering the operator key at the hidden prompt.

```bash
poetry run clear-attest review request.json --service-npub "$SERVICE_NPUB"
poetry run clear-attest sign request.json --service-npub "$SERVICE_NPUB" --output attestation.json
```

Return only the public attestation to the mint host.

```bash
docker compose exec -T clear-operator clear-root service commission < attestation.json
docker compose exec clear-operator clear-root service show
docker compose exec clear-operator clear-root service verify
```

Check a saved public response offline with
`poetry run clear-attest verify evidence.json --service-npub "$SERVICE_NPUB"`.
Optional relay publication is a separate step with
`clear-root service publish --relay ws://spurline:8080`.

The request is signed by the Clear service key. The attestation must be signed
by the exact requested operator and identify the same service and role. Clear
stores the complete public request, attestation, and service-signed descriptor
in its database and exposes them at `/v1/service-identity`. A Mainstay-managed
deployment wraps this exchange with `mainstay-local service commission clear`;
the Mainstay installation key never enters the Clear container.

Signed treasurer mutations start disabled. Commission the standalone mint and
then make the separate operator decision to enable them:

```bash
docker compose exec clear-operator clear-root treasury status
docker compose exec clear-operator clear-root verify
docker compose exec clear-operator clear-root treasury enable
docker compose exec clear-operator clear-root treasury status
```

`verify` creates a dedicated inactive commissioning CMU, exercises blinded
issuance, token encoding, swapping, proof-state checks, retirement, supply
reconciliation, encrypted key recovery, and audit records, and succeeds only
with zero commissioning units outstanding. It never issues against the
root/legacy CMU. Rerunning verification closes the treasury gate until the new
successful result is explicitly enabled.

Close the gate without invalidating existing Mint Notes or blocking holder
swaps:

```bash
docker compose exec clear-operator clear-root treasury disable \
  --reason "operator maintenance"
```

`docker compose down` stops the deployment without deleting the host data directory.

The proposed multi-currency and signed-treasurer architecture is described in
[Multi-Currency Treasurer Authorization](docs/MULTI-CURRENCY-TREASURER-AUTHORIZATION-DESIGN.md).
The accepted first-release rule that treasurers are optional, and that one
active treasurer `npub` maps to one CMU, is described in
[First-Release Treasurer and CMU Authority Model](docs/FIRST-RELEASE-TREASURER-CMU-AUTHORITY-MODEL.md).
The accepted custody and creation model for new keysets is described in
[Treasurer-Authorized Random Keysets](docs/TREASURER-AUTHORIZED-RANDOM-KEYSETS-DESIGN.md).
The step-by-step operator and treasurer procedure is described in
[Treasurer Onboarding Runbook](docs/TREASURER-ONBOARDING-RUNBOOK.md).
The required acceptance gate before treasurer access is described in
[Root Commissioning and Treasury Readiness](docs/ROOT-COMMISSIONING-AND-TREASURY-READINESS-DESIGN.md).
The accepted implementation boundary for the first release is described in
[First Release Scope](docs/FIRST-RELEASE-SCOPE.md).

**Keep existing mints on SQLite.** Clear supports
[optional PostgreSQL for new mints](docs/CLEAR-MINT-DATA-SCHEMA.md#stage-2--opt-in-postgresql-storage).
Phase 3 adds an [offline transfer and recovery rehearsal](docs/CLEAR-MINT-DATA-SCHEMA.md#stage-3--prove-parity-and-recovery-offline).
Changing a database URL does not transfer balances, spent proofs, keysets or
recovery records. Production cutover remains a separate step.

The schema, CMU separation rules, and keyset storage model are
described in
[Clear Mint Data Schema](docs/CLEAR-MINT-DATA-SCHEMA.md).
The recommended production operations, backup, supply-limit, monitoring, and
public-edge hardening work is described in
[Clear DevOps Recommendations](docs/CLEAR-DEVOPS-RECOMMENDATIONS.md).
The current privileged root issuance, local JSON root wallet, token retirement,
and NIP-59 delivery path are described in
[Root CMU Issuance and Delivery](docs/ROOT-CMU-ISSUANCE-AND-DELIVERY.md).
The distinction among protocol transferability, operational availability,
recipient acceptance, and treasury authority is defined in
[CMU Transferability, Acceptance, and Authority](docs/CMU-TRANSFERABILITY-ACCEPTANCE-AND-AUTHORITY.md).
The complete cross-product milestone is recorded in
[Transferable Clear Mint Unit Milestone](docs/TRANSFERABLE-CMU-MILESTONE-2026-08-17.md).
The working multi-community treasurer flow is recorded in
[Treasurer-Authorized CMU Milestone](docs/TREASURER-AUTHORIZED-CMU-MILESTONE-2026-09-03.md).

## Relationship to Cashu

Clear follows the Cashu protocol's standard cryptographic and circulation
model. It is best understood as a treasury-governed application of Cashu, not
as a competing ecash protocol. Its `clear` issuance and retirement method is
experimental and is not a published Cashu NUT. Standard wallets may require
explicit support for keyset-bound CMU identifiers, multiple policy domains,
and this authorization and settlement method.

The architectural boundary is documented in
[Cashu Decoupled: Clear's Treasury Mint Model](docs/CASHU-DECOUPLED-TREASURY-MINT-MODEL.md).

- [Cashu protocol specifications](https://github.com/cashubtc/nuts)
- [Nutshell reference implementation](https://github.com/cashubtc/nutshell)

## License

MIT

### Refresh readiness contract

Use `./refresh-containers.sh --timeout 300` to pull fast-forward updates and
recreate the full deployment with a bounded readiness wait. The timeout is in
seconds (1–3600); it applies to startup readiness, not image build time. All
required services must pass Docker readiness before success is reported.
Docker Compose with `--wait` and `--wait-timeout` support is required. Failures
report service state, recent health-check output and logs; they do not delete
volumes, reset payment records or attempt an automatic data rollback.
Review diagnostic output for secrets before sharing it.

Standalone refresh defaults to 120 seconds; Mainstay and OakGate full-stack
startup default to 300 seconds. OakGate's `./refresh-app.sh --timeout 120`
remains app-only and leaves Keycloak and Redis running. Application checks
(login, public HTTPS, record retrieval and a small payment) remain separate
from container readiness. Never run two refresh operations concurrently.

## Cryptographic dependency boundary

Clear uses Stroma's `CurvePoint` and `CURVE_ORDER` API for secp256k1 point
operations. Stroma owns the coincurve dependency, which uses libsecp256k1;
Clear has no direct coincurve dependency. Cashu hash-to-curve, denomination
key derivation, blinding/unblinding, and proof verification remain in Clear.

The Stroma dependency tracks `main` in `pyproject.toml`; `poetry.lock` records
the exact resolved commit for reproducible installs. Use
`poetry update stroma-nostr` to advance to the latest branch revision. Ordinary
`poetry install` uses the locked commit, and changes in a sibling Stroma checkout
do not update Clear automatically. Run both libraries' tests when updating this
boundary. Existing CMU identities and signature
outputs are covered by a fixed pre-migration regression vector.
