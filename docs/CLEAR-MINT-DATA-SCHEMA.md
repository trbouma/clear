# Clear Mint Data Schema

Status: Current implementation note

This document describes the storage schema used by the Clear mint, how
records are separated for each Clear Mint Unit (CMU), and what the mint stores
or generates for keysets.

Clear stores all CMUs for one mint deployment in one database. SQLite is the
default. PostgreSQL is available for separately provisioned new mints.
Separation is logical, not one database file per CMU. Every supply-changing
record is bound to a keyset, and each keyset defines one CMU.

```text
one Clear deployment
  -> one SQLite or PostgreSQL database
  -> many keyset rows in cmus
  -> one CMU per keyset
  -> issuance, swap, retirement, and audit rows scoped by keyset_id
```

Wallets and applications must keep balances separated by:

```text
mint URL + unit + keyset ID
```

Friendly names and unit aliases are display hints only.

## Optional payment inbox

[Mint-Assisted Payment Requests](MINT-ASSISTED-PAYMENT-REQUESTS.md) use
`payment_requests` on SQLite or `clear_payments.requests` on PostgreSQL.
A quote pins its mint, CMU, keyset, amount, expiry, receiver and relay.
Creation retry digests and claim verifiers are stored separately from
the public ID. A unique delivery event and an authenticated encrypted
candidate support restart recovery. The swap replaces the candidate with
an encrypted result inside the spent-proof and audit transaction.
The runtime may update only state, event and sealed contents on PostgreSQL.
Expiry is derived for unsettled requests. Paid records remain recoverable.

Back up the optional schema with the ledger and retain the mint master
secret separately. The SQLite baseline recognizes the optional table.
Core SQLite to PostgreSQL transfer refuses a nonempty payment table to
avoid silently dropping recoverable claims.

## Identity Model

The current implementation stores both:

- `keyset_id`: the full Cashu keyset identifier used by proofs and key
  discovery; and
- `unit`: the protocol unit string displayed to wallets, currently
  `cmu-<keyset_fingerprint>`.

The keyset fingerprint is derived from the keyset public keys. The full keyset
ID is also derived from the keyset public keys and unit. A CMU row stores both
values so clients can bind display, proofs, and ledger state to the same
underlying keyset.

## Table Summary

| Table | Purpose | CMU separation |
| --- | --- | --- |
| `mint_metadata` | Database schema and root keyset identity binding | Deployment-level |
| `cmus` | CMU registry, display metadata, public keys, and key material metadata | One row per keyset/CMU |
| `treasurers` | Authorized treasurer public keys | One treasurer may be bound to multiple CMUs |
| `treasurer_grants` | Single-use keyset/CMU creation grants | Consumed grant records resulting `keyset_id` |
| `treasury_nonces` | Replay protection for signed treasury requests | Shared replay set across treasury actions |
| `commissioning_verifications` | Durable root-verification results and non-secret evidence | One row per verification run |
| `treasury_state` | Fail-closed treasury enablement state | Deployment-level singleton |
| `service_commissioning` | Mint-service commissioning state and signed event records | Deployment-level singleton |
| `mint_quotes` | Issuance authorization quotes | Each quote records `keyset_id` and `unit` |
| `issue_batches` | Idempotency records for mint requests | Indirectly scoped by quote |
| `signed_outputs` | Blinded outputs already signed by the mint | Each signed output records `keyset_id` |
| `spent_proofs` | Nullifier/spent-state records | Each spent proof records `keyset_id` |
| `audit_log` | Supply and operator action history | Each audit row records `keyset_id` |

## SQLite Operational Model

Clear uses SQLite as the authoritative first-release store. Startup sets the
database to WAL mode, then normal request connections use foreign-key
enforcement, `synchronous=NORMAL`, and a 30-second busy timeout. Write
operations that change issuance, spent-state, CMU, treasurer, grant, nonce, or
readiness state use `BEGIN IMMEDIATE`, so accounting mutations are serialized
by SQLite.

Schema version 5 adds durable indexes for the highest-growth and most common
CMU-scoped query paths:

- supply summaries and audit totals by `audit_log.keyset_id` and `action`;
- proof diagnostics by `signed_outputs.keyset_id` / `operation`;
- spent-state diagnostics by `spent_proofs.keyset_id` / `reason`;
- quote metrics by `mint_quotes.keyset_id`;
- treasurer grant lookup by `npub`, `status`, creation time, and `keyset_id`;
- CMU lookup by treasurer, status, and public listing state;
- commissioning verification status checks; and
- treasury nonce diagnostics by public key and action.

The in-process keyset cache is still used for signing, but public keyset
discovery, exact keyset lookup, quote creation, and quote issuance refresh the
cache when they observe a keyset that was created by another running process.
That keeps SQLite deployments usable with more than one process while retaining
SQLite's single-writer accounting boundary.

## `mint_metadata`

`mint_metadata` is a small key/value table:

```sql
key TEXT PRIMARY KEY
value TEXT NOT NULL
```

It currently stores:

- `schema_version`;
- root/legacy `keyset_id`;
- root/legacy `keyset_fingerprint`; and
- root/legacy `protocol_unit`; and
- `mint_service_npub` after a service identity has been configured.

On startup, Clear checks that the configured root keyset still matches the
database identity. If the configured root keyset differs from the persisted
identity, startup fails instead of silently serving an existing ledger under a
new keyset.

The mint-service entry stores only the public `npub`. The corresponding
`CLEAR_MINT_SERVICE_NSEC` remains outside SQLite. An older database without
this entry may adopt its first configured service identity. Once recorded,
startup fails if the configured key is missing or derives a different `npub`.

## `service_commissioning`

`service_commissioning` is a singleton containing the public evidence for the
current service-operator relationship:

```sql
id INTEGER PRIMARY KEY CHECK (id = 1)
state TEXT NOT NULL
operator_npub TEXT
request_event TEXT
attestation_event TEXT
descriptor_event TEXT
updated_at INTEGER NOT NULL
```

The three event columns contain complete signed Nostr event JSON. The service
commissioning request and descriptor are signed by the mint-service key; the
operator attestation is signed by the requested operator. Clear verifies the
whole chain before changing `state` to `commissioned` and can verify it again
without relay access. No private key is stored in this table.

## `cmus`

`cmus` is the CMU and keyset registry:

```sql
keyset_id TEXT PRIMARY KEY
unit TEXT NOT NULL UNIQUE
fingerprint TEXT NOT NULL
status TEXT NOT NULL
friendly_name TEXT
friendly_unit_alias TEXT
treasurer_npub TEXT
material_kind TEXT NOT NULL
encrypted_secret TEXT
public_keys TEXT NOT NULL
max_order INTEGER NOT NULL
created_at INTEGER NOT NULL
activated_at INTEGER
```

Each row represents one keyset and therefore one CMU.

Stored values:

- `keyset_id`: full keyset identifier.
- `unit`: wallet-facing protocol unit, currently `cmu-<fingerprint>`.
- `fingerprint`: short keyset fingerprint used in the unit string.
- `status`: `active` for ordinary CMUs and `commissioning` for inactive,
  test-only verification keysets; future lifecycle states include suspended,
  redemption-only, migrating, and retired.
- `friendly_name`: wallet-facing display name, such as `Food Share Credits`.
- `friendly_unit_alias`: wallet-facing unit label, such as `shares`.
- `treasurer_npub`: authorized treasurer public key for treasurer-created
  CMUs, or `NULL` for the root/legacy CMU.
- `material_kind`: identifies how key material is controlled.
- `encrypted_secret`: encrypted random keyset secret for treasurer-created
  CMUs, or `NULL` for the root/legacy CMU.
- `public_keys`: JSON object of denomination amount to compressed secp256k1
  public key.
- `max_order`: largest power-of-two denomination order in the keyset.
- `created_at` and `activated_at`: Unix timestamps.

`/v1/keysets`, `/v1/keys`, and `/v1/keys/{keyset_id}` are generated from this
registry and include the public keys and display metadata needed by wallets.

## Keyset Material Kinds

Clear currently recognizes three key material kinds.

### `legacy-derived-v1`

The root/legacy keyset is derived at process startup from:

```text
CLEAR_MASTER_SECRET
optional CLEAR_ROOT_AUTHORITY_NPUB
max_order
```

For each supported denomination, Clear derives a private signing key with HMAC:

```text
HMAC-SHA256(
  derivation_secret,
  "clear-keyset-v2:<amount>"
)
```

The digest is reduced to a valid secp256k1 scalar. The matching compressed
public key is stored in `cmus.public_keys`.

For this keyset:

- `material_kind` is `legacy-derived-v1`;
- `encrypted_secret` is `NULL`;
- `treasurer_npub` is `NULL`;
- CMU display labels are populated from `CLEAR_CURRENCY_ALIAS` and
  `CLEAR_CURRENCY_UNIT_ALIAS`; the homepage title is separately controlled by
  `CLEAR_MINT_TITLE`, and the homepage tagline by `CLEAR_MINT_TAG_LINE`; and
- changing `CLEAR_MASTER_SECRET` or `CLEAR_ROOT_AUTHORITY_NPUB` changes the
  root keyset and must not be applied to an existing database.

### `random-encrypted-v1`

Treasurer-created CMUs use independent random keyset secrets generated inside
the mint:

```text
secret = 32 random bytes, hex encoded
```

The random secret is the parent material for the same denomination-key
derivation process used by `legacy-derived-v1`. The raw random secret is not
returned through the API.

For this keyset:

- `material_kind` is `random-encrypted-v1`;
- `treasurer_npub` stores the authorized treasurer public key;
- `public_keys` stores the public denomination keyset descriptor;
- `encrypted_secret` stores an authenticated-encryption envelope; and
- the grant that created it records the resulting `keyset_id`.

The encrypted secret envelope is JSON:

```json
{
  "format": "aes-256-gcm",
  "key_version": "clear-key-encryption-v1",
  "nonce": "<12-byte nonce hex>",
  "ciphertext": "<ciphertext and tag hex>"
}
```

The AES-GCM key is derived from the configured key-encryption material:

```text
SHA256("clear-key-encryption-v1:" + key_encryption_key)
```

The associated data is:

```text
clear-random-keyset-secret-v1
```

In the current app wiring, `CLEAR_KEY_ENCRYPTION_KEY` is preferred when set;
otherwise Clear falls back to `CLEAR_MASTER_SECRET` for development
compatibility. A real deployment should use and back up a separate
`CLEAR_KEY_ENCRYPTION_KEY`.

The treasurer `nsec` is authorization material, not keyset custody material. It
does not derive, decrypt, export, or store this random keyset secret. The mint
operator is responsible for safeguarding the key-encryption material, encrypted
secret envelope, database backups, host/container access, and runtime signing
paths that can decrypt or use the secret.

A compromised treasurer `nsec` can authorize actions for the CMU while that
treasurer remains active. A compromised keyset secret can create valid Mint
Notes outside the ledger and bypass software authorization checks. Those are
different failure modes, and keyset-secret compromise is the deeper
supply-integrity failure.

### `commissioning-random-encrypted-v1`

Commissioning CMUs use the same encrypted random-key mechanism and custody
boundary as `random-encrypted-v1`. Their `material_kind` is
`commissioning-random-encrypted-v1`. They remain inactive for public quote
creation and are retained as verification evidence.

## Treasurer Tables

### `treasurers`

```sql
npub TEXT PRIMARY KEY
status TEXT NOT NULL
added_at INTEGER NOT NULL
updated_at INTEGER NOT NULL
removed_at INTEGER
```

The mint stores treasurer public keys only. A treasurer `nsec` must never be
stored in configuration, the database, logs, backups, or API requests.

In the first release, a treasurer is expected to control at most one active CMU.

### `treasurer_grants`

```sql
id TEXT PRIMARY KEY
npub TEXT NOT NULL
scope TEXT NOT NULL
max_uses INTEGER NOT NULL
uses INTEGER NOT NULL DEFAULT 0
status TEXT NOT NULL
created_at INTEGER NOT NULL
updated_at INTEGER NOT NULL
consumed_at INTEGER
keyset_id TEXT
```

The current grant scope is `keyset:create`. A grant starts as pending, can be
used once, and is consumed when the CMU is created. When consumed, the grant row
records the new `keyset_id`.

The mint rejects a new grant for an active treasurer only while another grant
for that treasurer is still pending.

### `treasury_nonces`

```sql
nonce TEXT PRIMARY KEY
pubkey TEXT NOT NULL
action TEXT NOT NULL
created_at INTEGER NOT NULL
```

This table prevents replay of signed treasury envelopes. It is shared across
treasury actions such as:

- `cmu:create`;
- `cmu:info`; and
- `quote:authorize`.

## Commissioning Tables

### `commissioning_verifications`

Each root verification run records its identifier, profile version, status,
configuration fingerprint, Clear version, schema version, commissioning
keyset, timestamps, issued and retired totals, non-secret check evidence, and
an optional failure reason. Evidence is stored as canonical JSON with a digest.

Successful verification requires equal issued and retired totals and zero
outstanding commissioning supply. Failed and superseded runs remain available
for audit. Each run uses a new test-only commissioning CMU.

### `treasury_state`

`treasury_state` is a singleton row containing:

```sql
id INTEGER PRIMARY KEY
enabled INTEGER NOT NULL
verification_id TEXT
reason TEXT NOT NULL
updated_at INTEGER NOT NULL
```

Clear creates this row disabled. Enabling it requires a successful verification
whose configuration fingerprint still matches the running mint. A new
verification, failed verification, explicit disable action, or critical
configuration change closes the gate.

The gate applies to signed CMU creation and signed quote authorization. It does
not block root-local operator recovery, proof-state queries, retirement, or
holder swaps involving existing Mint Notes.

## Issuance Tables

### `mint_quotes`

```sql
id TEXT PRIMARY KEY
keyset_id TEXT NOT NULL
unit TEXT NOT NULL
amount_requested INTEGER NOT NULL
amount_paid INTEGER NOT NULL DEFAULT 0
amount_issued INTEGER NOT NULL DEFAULT 0
memo TEXT
created_at INTEGER NOT NULL
updated_at INTEGER NOT NULL
```

Each quote is bound to a CMU by `keyset_id` and `unit`.

Quote creation resolves the requested `unit` to one known keyset. Operator or
treasurer authorization updates `amount_paid`. Minting consumes authorized
quote capacity by increasing `amount_issued`.

Treasurer issuance works by:

```text
clear-treasury issue
  -> signed cmu:info resolves treasurer key to one active CMU
  -> quote is created for that CMU unit
  -> signed quote:authorize proves treasurer authority
  -> blinded outputs are minted against the quote keyset
```

### `issue_batches`

```sql
request_hash TEXT PRIMARY KEY
quote_id TEXT NOT NULL
amount INTEGER NOT NULL
signatures TEXT NOT NULL
```

This table provides idempotency for mint requests. The request hash is computed
from the quote ID and canonical blinded-output payload. If the same request is
submitted again, Clear returns the same signatures.

`issue_batches` is scoped to a CMU indirectly through `quote_id`, because each
quote records its `keyset_id`.

### `signed_outputs`

```sql
b_ TEXT PRIMARY KEY
keyset_id TEXT NOT NULL
amount INTEGER NOT NULL
c_ TEXT NOT NULL
operation TEXT NOT NULL
created_at INTEGER NOT NULL
```

This table records every blinded output signed by the mint. It prevents the
same blinded output from being signed twice.

Each row records the signing `keyset_id`. This allows inspection by CMU, while
the primary key remains global for the mint database.

The public NUT-09 endpoint reads committed rows from this table in one
query. It matches the original blinded point and exact keyset ID and uses
the stored denomination. A positive denomination must match. Zero is an
unknown denomination for restoration only. Neither the signer nor treasury
authorization runs during a lookup. Preserve these rows for both replay
protection and recovery, including for older keysets and spent Mint Notes.

The endpoint uses the existing schema and index. No migration or backfill
is needed. After a normal container refresh, verify public
`GET /v1/info` advertises NUT-09 and check that an unknown blinded output
for the configured keyset returns empty arrays. Verify the operator-only
surface omits the restore route. Keep request and response bodies out of logs.

## Spent-State Tables

### `spent_proofs`

```sql
y TEXT PRIMARY KEY
keyset_id TEXT NOT NULL
amount INTEGER NOT NULL
reason TEXT NOT NULL
spent_at INTEGER NOT NULL
```

`y` is the proof secret mapped to curve point form. It is the nullifier used for
spent-state checks.

Each spent row records the `keyset_id` of the CMU whose proof was spent. Swaps
and retirements both spend input proofs. A proof can only be verified against
the keyset named by the proof ID, and mixed-keyset input sets are rejected.

Current spend reasons include:

- `swap`; and
- `retire`.

## Audit Table

### `audit_log`

```sql
id INTEGER PRIMARY KEY AUTOINCREMENT
action TEXT NOT NULL
keyset_id TEXT NOT NULL
amount INTEGER NOT NULL
reference TEXT
created_at INTEGER NOT NULL
```

The audit log records supply-changing actions and operator/treasury actions.
Rows are scoped by `keyset_id`.

Current action values include:

- `authorize`;
- `issue`;
- `swap`;
- `retire`;
- `treasurer:add`;
- `treasurer:grant`;
- `treasurer:grant-consume`;
- `cmu:create`;
- `cmu:create:treasury`;
- `cmu:label`;
- `commissioning:start`;
- `commissioning:verified`;
- `commissioning:failed`;
- `treasury:enable`; and
- `treasury:disable`.

The current `clear-root summary` command reports the legacy/root keyset totals.
Per-CMU summary views are a natural follow-on improvement.

## CMU Separation Rules

Clear separates CMU state in these ways:

- The `cmus` table has one row per keyset/CMU.
- Every quote records `keyset_id` and `unit`.
- Issuance uses the quote's `keyset_id`, not the mint's first keyset.
- Signed outputs record the keyset that produced the signature.
- Swap inputs must all belong to one keyset.
- Swap outputs must use the same keyset as the inputs.
- Retire inputs must all belong to one keyset.
- Spent-proof rows record the keyset whose proofs were spent.
- Audit rows record the keyset affected by the action.
- Public key discovery exposes active and inactive keysets separately and marks
  their active state explicitly.

Clear does not currently support cross-CMU swaps or implicit equivalence
between CMUs. If a holder has Mint Notes from two CMUs, those are two separate
balances even when they share the same mint operator or friendly name.

## Shared State Across CMUs

Some state is shared at the deployment level:

- one SQLite database file;
- one `mint_metadata` identity binding for the root/legacy keyset;
- one optional mint-service `npub` sentinel;
- one service commissioning evidence singleton;
- one treasurer registry;
- one nonce replay table;
- one commissioning history and treasury-state singleton;
- one audit table with keyset-scoped rows;
- one public mint URL; and
- one operator API boundary.

This means separation is enforced by schema fields, runtime validation, and
query behavior rather than by separate physical database files.

## Startup Behavior

On startup, Clear:

1. creates tables if needed;
2. records or verifies the schema version;
3. verifies the root/legacy keyset identity against `mint_metadata`;
4. records or verifies the configured mint-service `npub` sentinel;
5. creates the service commissioning state as `bootstrapped` when absent;
6. adds any missing display metadata columns;
7. creates required SQLite indexes;
8. inserts the legacy CMU row if absent;
9. populates legacy display metadata from configuration if unset;
10. decrypts persisted random and commissioning keyset secrets;
11. re-derives their public keys, fingerprints, units, and keyset IDs;
12. creates the fail-closed treasury-state singleton when absent;
13. invalidates enabled readiness when the critical configuration fingerprint
   changes; and
14. refuses startup if persisted keyset identity does not match the decrypted
   secret.

This prevents the mint from silently advertising or signing for a keyset whose
stored descriptor does not match its key material.

## What Is Not Stored

The mint must not store:

- the mint-service `nsec`;
- treasurer `nsec` values;
- unencrypted random keyset secrets for treasurer-created CMUs;
- recipient wallet private keys;
- local treasurer wallet proofs, except in the treasurer's own local
  `clear-treasury` wallet file outside the mint database; or
- bearer tokens delivered to recipient wallets, except insofar as their proofs
  later appear as spent nullifiers.

## Operational Notes

Backups of the mint database are sensitive. They include encrypted keyset
secrets, public key descriptors, treasurer authority records, grant history,
issuance records, signed-output records, spent-proof state, and audit history.

For treasurer-created CMUs, a database backup is not sufficient by itself. The
operator also needs the correct key-encryption material, preferably
`CLEAR_KEY_ENCRYPTION_KEY`, to decrypt random keyset secrets after restore.

The mint operator is ultimately responsible for that key-encryption material
and for every environment that can decrypt and use the keyset secret. The
treasurer never needs, receives, or backs up the keyset secret for their CMU.

For the root/legacy CMU, restore requires the same `CLEAR_MASTER_SECRET`, and
if configured, the same `CLEAR_ROOT_AUTHORITY_NPUB`, because the keyset is
derived rather than stored as an encrypted random secret.


## PostgreSQL migration

Phases 1 through 3 are implemented. Existing deployments continue using
SQLite. Snapshot, import and comparison are separate from startup.
Production cutover remains a separate future operation.

### Baseline and design choice

A disposable mint at revision `44e8c8f`, schema version 5, produced the 13 application tables
above and 11 explicit indexes. The SQLite baseline passed 287 tests and
Ruff. Both Compose services originally passed the same SQLite file to
`clear`. The operator service runs the `all` surface, so stopping public
traffic alone does not stop writers.

Keep the existing Store interface and shared business rules. Use synchronous
psycopg for PostgreSQL, following Spurline's explicit backend selection.
Adopt OakGate's separate migration role, versioned schema and conservative
writer serialization. Prefer a dedicated PostgreSQL 17 service, private
network, database and storage volume for Clear. Keep the mint's deployment
and credentials independent of OakGate and Spurline.

- [OakGate storage and locking](https://github.com/trbouma/oakgate/blob/main/docs/032-postgresql-storage.md)
  and [controlled cutover](https://github.com/trbouma/oakgate/blob/main/docs/033-postgresql-cutover.md)
- [Spurline offline migration](https://github.com/trbouma/spurline/blob/main/docs/sqlite-postgresql-migration.md)

### Stage 1 — SQLite baseline and offline preflight

The [frozen v5 manifest](../src/clear/sqlite_v5.sql) records the tables,
constraints and explicit indexes of a freshly initialized disposable mint.
It is an inspection reference only. Never apply this file to mint storage.
A future schema change needs a separately reviewed baseline.

Use a **protected, offline, standalone SQLite-native backup** containing all
committed WAL data. Keep it in a private directory. Do not point the tool at
the running mint or copy just the main database file from a WAL deployment.
Do not remove journal or WAL files to make a check pass. Create a new
consistent backup instead.

```sh
poetry run python -m clear.sqlite_baseline /secure/offline/clear-backup.sqlite3
```

The [inspector](../src/clear/sqlite_baseline.py) requires an explicit path.
It refuses visible WAL, shared memory or journal sidecars. It opens the
snapshot read-only in immutable mode, which assumes nobody can change it.
The absence of sidecars cannot prove a snapshot is complete or offline.
It builds the reference schema in memory and never loads mint settings,
calls Store initialization, decrypts keysets, signs notes or repairs rows.

Exit 0 reports the schema version, explicit index count and per-table row
counts as JSON. Treat counts as operational information. A failed check
exits nonzero. Investigate the source version or backup before continuing.
Do not change identity, readiness or accounting data to pass the check.

The checks cover:

- version, schema definitions, SQLite integrity, foreign keys, required
  values, primary keys and storage classes. The three additive CMU fields
  may appear in different positions on upgraded deployments.
- root metadata binding, material categories, singleton state, latest
  successful verification when enabled, grant usage, audit sequence and
  basic JSON container structure.
- quote capacity and issuance batches, signed output totals per issuing
  quote, and issuance, swaps and retirement reconciled independently per
  keyset against the audit log. No amounts are combined across CMUs.

This is a compatibility check. It cannot establish the authenticity of
a backup, verify private key availability, validate cryptographic evidence
or prove that all historical rows are present. Restore testing and a full
source-to-target comparison remain necessary before cutover.

The [disposable contract suite](../tests/test_sqlite_baseline.py) exercises
a committed WAL backup, commissioning history with tied timestamps, a
treasurer-created CMU, outstanding and partially issued quotes, issuance
retries, grant replay, swaps, retirement and NUT-09 recovery. A restored
note must be spendable once. The source must retain its original state.
Run the focused checks with `poetry run pytest tests/test_sqlite_baseline.py`.

### Stage 2 — Opt-in PostgreSQL storage

**Keep every existing mint on SQLite.** Changing a URL cannot transfer
outstanding credits, issuance promises, spent-proof history or service
identity. Never initialize an empty database with an existing mint's keys.
Stage 3 supplies an offline importer and parity checks. There is no
automatic migration, dual write or fallback to another backend.

#### Selecting storage

| Selection | Required settings | Behavior |
| --- | --- | --- |
| SQLite (default) | Omit `CLEAR_STORAGE` or use `sqlite`. Leave `CLEAR_POSTGRES_URL` unset. | The CLI honors `--database`, then `CLEAR_DATABASE`, then `./data/clear.sqlite3`. |
| PostgreSQL | Set `CLEAR_STORAGE=postgresql` and `CLEAR_POSTGRES_URL` with explicit user, host and database. | Omit `--database` and unset `CLEAR_DATABASE`. An unreachable, empty, incompatible or differently bound target stops startup. |

Compose passes the same backend and runtime URL to `clear` and
`clear-operator`. The image runs in `/app`, so the default file remains
`/app/data/clear.sqlite3`. Keep the existing `CLEAR_DATA_DIR` mount for the
root wallet even with PostgreSQL. Back up that wallet separately alongside
the database. Compose does not provision PostgreSQL. Supply a dedicated
private PostgreSQL 17 database reachable from both services.

#### Installing a disposable or new mint

1. Create an empty UTF-8 database with a dedicated installation owner and a
   separate login for Clear. Give the runtime login CONNECT only, no role
   memberships or administrative privileges. Revoke CREATE on schema
   `public` from PUBLIC in this database. Use private networking and verified
   TLS for remote connections. Keep all URLs out of logs and version control.
2. Export `CLEAR_MIGRATION_DATABASE_URL` for the owner and
   `CLEAR_POSTGRES_RUNTIME_ROLE` for the login name in a private provisioning
   shell. Supply these through the process environment. Never pass the owner
   URL to either service.
3. Choose **one** installation mode. Both require an empty target and run
   transactionally. The default installs [physical revision 1](../src/clear/postgres_0001.sql)
   in schema `clear_mint` without loading a mint or requiring any signing keys.
   This empty schema cannot serve requests.

   ```bash
   poetry run python -m clear.postgres_admin init
   ```

   For a **brand new mint only**, use an isolated working directory with
   fresh Clear secrets, the PostgreSQL runtime settings above and the same
   host, port and database as the owner. Run this command *instead of* plain
   `init`. It binds the identity and creates the initial CMU with treasury
   operations disabled. It cannot seed a previously installed schema.

   ```bash
   poetry run python -m clear.postgres_admin init --new-mint
   ```

4. Remove the migration credentials. With only the exported runtime URL,
   verify the schema and grants using a read-only transaction.

   ```bash
   unset CLEAR_MIGRATION_DATABASE_URL CLEAR_POSTGRES_RUNTIME_ROLE
   poetry run python -m clear.postgres_admin check
   ```

   This check covers physical storage only. Startup additionally checks
   logical schema v5, keyset, unit, service identity and singleton rows,
   loads encrypted CMUs and invalidates stale readiness. Use the usual root
   verification and treasury enablement process for a new mint.

#### Transaction and recovery behavior

The public and operator processes share the Store rules and psycopg
transaction adapter. Every PostgreSQL writer acquires the same
transaction-scoped advisory lock in a separate statement before accounting
reads under READ COMMITTED. Read paths use repeatable, read-only snapshots.
Lock waits are limited to five seconds and statements to 30 seconds. Driver
errors return a generic HTTP 503 during requests. Check quote state, proof
state or restore results after a lost response before attempting another
operation. Clear does not automatically replay an ambiguous commit.

Amounts, counters and timestamps use BIGINT. Unique constraints protect
blinded outputs, spent proofs, issuance hashes and treasury nonces.
Generated audit IDs and verification order preserve insertion order even
when timestamps tie. The offline importer copies the original audit IDs,
maps SQLite row order to verification order and advances both sequences
beyond the source high-water marks. The physical revision and catalog
signature are independent of the logical commissioning fingerprint.

#### Isolated regression tests

Run as a non-root user with PostgreSQL 17 `initdb` and `pg_ctl` on PATH.
The opt-in suite creates and removes a temporary cluster in a private
directory, disables TCP and uses synthetic identities and separate roles.
It accepts no external test database URL. Run from a clean checkout without
deployment secrets. The standard test command needs no PostgreSQL server.

```bash
poetry run pytest
CLEAR_TEST_POSTGRES=1 poetry run pytest
```

Coverage includes provisioning, permissions, schema drift, concurrent
issuance and swaps, failed-transaction rollback, restoration, CMU discovery,
commissioning and restart behavior. This does not establish parity for an
imported production ledger.

### Stage 3 — Prove parity and recovery offline

**Leave the authoritative mint on SQLite.** This stage transfers an offline
copy to a disposable PostgreSQL database. It does not switch either service,
move the root wallet, configure keys or open the copy to holders. Never
expose a rehearsal mint to wallet traffic. A duplicate ledger with access
to production keys could accept a second spend.

#### Capture and validate a consistent snapshot

Use a private, protected workspace with sufficient space for the source,
snapshot, database and archive. Keep backups, dumps and reports outside
Git. Protect them as mint data. For a rehearsal use an authorized offline
source with its committed WAL intact. Use a new destination filename.

```sh
umask 077
mkdir -m 700 /secure/rehearsal
poetry run python -m clear.migration snapshot \
  /secure/source/clear.sqlite3 /secure/rehearsal/clear-v5.sqlite3
poetry run python -m clear.sqlite_baseline /secure/rehearsal/clear-v5.sqlite3
```

The [migration tool](../src/clear/migration.py) opens the source in
read-only mode and uses SQLite's native backup API. SQLite may need access
to its WAL and shared memory files. Only committed changes visible to the
snapshot are captured. Keep the source sidecars together. The backup runs
the Stage 1 checks before publishing the standalone file with private
permissions. Existing destinations and visible sidecars are refused.
Keep the completed snapshot immutable throughout import and comparison.

#### Import once and compare independently

Provision a separate empty UTF-8 PostgreSQL 17 database and roles as in
Stage 2. Block all application connections to it. Use a private environment
with the non-superuser schema owner's `CLEAR_MIGRATION_DATABASE_URL` and
`CLEAR_POSTGRES_RUNTIME_ROLE` exported. Use plain `init` without
`--new-mint`. Skip installation if the empty revision is already installed.
The example expects the URL to select a database named `clear_rehearsal`.

```sh
poetry run python -m clear.postgres_admin init
poetry run python -m clear.migration import /secure/rehearsal/clear-v5.sqlite3 \
  --database clear_rehearsal
poetry run python -m clear.migration compare /secure/rehearsal/clear-v5.sqlite3 \
  --database clear_rehearsal
```

Both commands require an explicit target name matching the owner's URL.
They check the physical revision, schema signature, isolation and sequence
configuration. They do not read mint settings, contact a wallet, sign notes
or decrypt keysets. The import holds the shared writer lock and exclusive
table locks. It refuses existing ledger rows or previously advanced
sequences. Do not clear or reseed a database to resolve an error.

The importer streams all 13 tables in dependency order using named columns.
The SQLite preflight reconciles per-CMU supply, swap and retirement totals,
authorized quote capacity, grants and verification state. An exact comparison
then checks every field of every row, including nulls, encrypted material,
signatures, request hashes, spent proofs, nonces and audit IDs. Both engines
sort by primary key using byte ordering for UTF-8 text. Verification order
uses the original SQLite rowid, including gaps. Transactional sequence
restarts preserve the audit high-water mark even after deletions.

A mismatch before commit rolls back rows and sequence changes. The separate
`compare` command opens a read-only transaction and repeats the checks.
Run it before starting services or making any test writes. A successful
command emits JSON with counts and exits zero. Treat any error as a stop
condition. If the connection fails during commit, check the target using
`compare` before deciding what happened. Never retry against a populated
database. Investigate failures on a fresh isolated copy.

#### Prove the backup can be restored

Use matching PostgreSQL 17 tools and private libpq service profiles. In this
example `clear_lab` selects the imported database and `clear_restore` selects
a second **empty** database with the same owner and roles. Restore the whole
archive, including schema and grants. Do not run `init` on the restore target.

```sh
pg_dump --dbname=service=clear_lab --format=custom \
  --file=/secure/rehearsal/clear.dump
pg_restore --dbname=service=clear_restore --exit-on-error --single-transaction \
  /secure/rehearsal/clear.dump
```

Set the migration URL privately to the second database, then repeat the
comparison against the original snapshot. Verify the restored grants with
the runtime URL pointing at the same restore target.

```sh
poetry run python -m clear.migration compare /secure/rehearsal/clear-v5.sqlite3 \
  --database clear_restore
unset CLEAR_MIGRATION_DATABASE_URL CLEAR_POSTGRES_RUNTIME_ROLE
poetry run python -m clear.postgres_admin check
```

The automated rehearsal uses synthetic identities and separate databases.
It checks recovery of original signatures, partial quote capacity, previously
spent notes, one-time spending of a valid pre-transfer note, restart,
cross-process CMU discovery and competing writes for quotes, proofs, grants
and nonces. It also injects a comparison failure and verifies rollback.
Run `CLEAR_TEST_POSTGRES=1 poetry run pytest` with the Stage 2 prerequisites
plus `pg_dump` and `pg_restore`. Test results on disposable data do not
certify a specific deployment. A protected rehearsal with that deployment's
snapshot and a separately planned cutover are still required.

### Stage 4 — Controlled cutover

Rehearse on a protected snapshot first. For the final transfer drain traffic,
stop both services and any other writers, retain a verified SQLite backup
and fence the old store against reopening. Preserve the existing mint URL,
service identity, root and key-encryption configuration separately. Import
and independently compare the final snapshot. Verify both surfaces against
the same target before reopening traffic. Do not issue or spend live notes
as an automatic health check.

**Rollback boundary:** Before any new authoritative writes, a failed switch
can return to the frozen source after stopping PostgreSQL writers and
checking both stores. Once PostgreSQL accepts new writes, reverting to the
old SQLite snapshot could lose issuance or make spent notes spendable again.
Stop traffic and recover from the current ledger or reconcile every change
before switching back. Never run both databases as independent authorities.

## Optional refresh receipts

[Mint-assisted refresh](MINT-ASSISTED-TOKEN-REFRESH.md) adds an optional
SQLite table `refresh_receipts` or PostgreSQL table `clear_refresh.receipts`.
Both contain a keyed lookup (primary key), keyed request binding, sealed
replacement response and indexed expiry in Unix seconds. The public runtime
gets schema usage and SELECT, INSERT and DELETE on the PostgreSQL receipt
table only. Core revision 1 permissions and SQLite v5 ledger rows retain
their existing meaning. Both refresh and [token splitting](MINT-ASSISTED-TOKEN-SPLITTING.md)
record ordinary swaps. Split receipts use a `split:` lookup prefix, independent
key derivation and an amount-bound request digest. Their sealed response
contains both legs. Original refresh lookups remain unchanged. No new
schema or grants are needed for a mint with this table.

Back up the **whole database** to preserve the recovery window. SQLite
preflight recognizes the exact optional table and index. Cross-backend
transfer refuses a nonempty receipt table. Drain both routes and prune receipts before
taking the final migration snapshot. Compare the core ledger before
provisioning the optional schema on PostgreSQL.
