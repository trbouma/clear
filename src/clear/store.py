"""Atomic accounting for Clear issuance and proof retirement."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from clear.crypto import Keyset
from clear.models import BlindedMessage, Proof, RestoreOutput
from clear.treasury_auth import TreasuryAuthError, npub_to_hex, verify_envelope


class ClearError(ValueError):
    pass


SCHEMA_VERSION = 5
COMMISSIONING_PROFILE_VERSION = 1


class Store:
    def __init__(
        self,
        database_path: Path | None,
        keyset: Keyset,
        *,
        postgres_url: str | None = None,
        key_encryption_key: str | None = None,
        legacy_friendly_name: str | None = None,
        legacy_friendly_unit_alias: str | None = None,
        configuration_fingerprint: str = "",
        software_version: str = "unknown",
        mint_service_npub: str | None = None,
    ):
        if (database_path is None) == (postgres_url is None):
            raise ValueError("choose exactly one Clear database")
        self.postgres_url = postgres_url
        self.database_path = database_path
        self.keyset = keyset
        self.key_encryption_key = key_encryption_key
        self.legacy_friendly_name = legacy_friendly_name
        self.legacy_friendly_unit_alias = legacy_friendly_unit_alias
        self.configuration_fingerprint = configuration_fingerprint
        self.software_version = software_version
        self.mint_service_npub = mint_service_npub
        self.keysets: dict[str, Keyset] = {keyset.id: keyset}
        self.keyset_order: list[str] = [keyset.id]

    def initialize(self) -> None:
        if self.postgres_url is not None:
            from clear.postgres import check_schema

            with self._transaction() as connection:
                check_schema(connection.raw)
                self._verify_postgres_mint(connection)
                self._load_persisted_keysets(connection)
                self._invalidate_stale_readiness(connection)
            return
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            self._configure_sqlite_database(connection)
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS mint_quotes (
                    id TEXT PRIMARY KEY,
                    keyset_id TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    amount_requested INTEGER NOT NULL,
                    amount_paid INTEGER NOT NULL DEFAULT 0,
                    amount_issued INTEGER NOT NULL DEFAULT 0,
                    memo TEXT,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS issue_batches (
                    request_hash TEXT PRIMARY KEY,
                    quote_id TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    signatures TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS signed_outputs (
                    b_ TEXT PRIMARY KEY,
                    keyset_id TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    c_ TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS spent_proofs (
                    y TEXT PRIMARY KEY,
                    keyset_id TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    spent_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    keyset_id TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    reference TEXT,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mint_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS treasurers (
                    npub TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    added_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    removed_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS treasurer_grants (
                    id TEXT PRIMARY KEY,
                    npub TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    max_uses INTEGER NOT NULL,
                    uses INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL,
                    consumed_at INTEGER,
                    keyset_id TEXT,
                    FOREIGN KEY(npub) REFERENCES treasurers(npub)
                );
                CREATE TABLE IF NOT EXISTS cmus (
                    keyset_id TEXT PRIMARY KEY,
                    unit TEXT NOT NULL UNIQUE,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    public_listing INTEGER NOT NULL DEFAULT 1,
                    friendly_name TEXT,
                    friendly_unit_alias TEXT,
                    treasurer_npub TEXT,
                    material_kind TEXT NOT NULL,
                    encrypted_secret TEXT,
                    public_keys TEXT NOT NULL,
                    max_order INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    activated_at INTEGER,
                    FOREIGN KEY(treasurer_npub) REFERENCES treasurers(npub)
                );
                CREATE TABLE IF NOT EXISTS treasury_nonces (
                    nonce TEXT PRIMARY KEY,
                    pubkey TEXT NOT NULL,
                    action TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS commissioning_verifications (
                    id TEXT PRIMARY KEY,
                    profile_version INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    configuration_fingerprint TEXT NOT NULL,
                    software_version TEXT NOT NULL,
                    schema_version INTEGER NOT NULL,
                    keyset_id TEXT NOT NULL,
                    started_at INTEGER NOT NULL,
                    completed_at INTEGER,
                    issued INTEGER NOT NULL DEFAULT 0,
                    retired INTEGER NOT NULL DEFAULT 0,
                    evidence TEXT,
                    failure_reason TEXT
                );
                CREATE TABLE IF NOT EXISTS treasury_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    enabled INTEGER NOT NULL DEFAULT 0,
                    verification_id TEXT,
                    reason TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS service_commissioning (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state TEXT NOT NULL,
                    operator_npub TEXT,
                    request_event TEXT,
                    attestation_event TEXT,
                    descriptor_event TEXT,
                    updated_at INTEGER NOT NULL
                );
                """
            )
            connection.execute(
                "INSERT INTO mint_metadata(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                ("schema_version", str(SCHEMA_VERSION)),
            )
            self._bind_mint_identity(connection)
            self._bind_mint_service_identity(connection)
            self._ensure_cmu_columns(connection)
            self._ensure_indexes(connection)
            self._seed_mint(connection)

    def _verify_postgres_mint(self, connection) -> None:
        # Only explicit provisioning may create identities or singletons.
        rows = connection.execute("SELECT key, value FROM mint_metadata")
        metadata = {row["key"]: row["value"] for row in rows}
        if (
            metadata.get("schema_version") != str(SCHEMA_VERSION)
            or metadata.get("keyset_id") != self.keyset.id
            or metadata.get("keyset_fingerprint") != self.keyset.fingerprint
            or metadata.get("protocol_unit") != self.keyset.unit
            or metadata.get("mint_service_npub") != self.mint_service_npub
        ):
            raise RuntimeError("PostgreSQL mint identity or schema mismatch")
        if not connection.execute(
            "SELECT 1 FROM cmus c, treasury_state t, service_commissioning s "
            "WHERE t.id=1 AND s.id=1 AND c.keyset_id=? AND c.unit=? "
            "AND c.fingerprint=? AND c.material_kind='legacy-derived-v1'",
            (self.keyset.id, self.keyset.unit, self.keyset.fingerprint),
        ).fetchone():
            raise RuntimeError("incomplete PostgreSQL mint state")

    def _seed_mint(self, connection) -> None:
        self._ensure_legacy_cmu(connection)
        self._ensure_legacy_cmu_display_metadata(connection)
        self._load_persisted_keysets(connection)
        now = self._now()
        connection.execute(
            "INSERT INTO treasury_state "
            "(id, enabled, verification_id, reason, updated_at) "
            "VALUES (1, 0, NULL, 'verification required', ?) "
            "ON CONFLICT(id) DO NOTHING",
            (now,),
        )
        connection.execute(
            "INSERT INTO service_commissioning "
            "(id, state, operator_npub, request_event, attestation_event, "
            "descriptor_event, updated_at) "
            "VALUES (1, 'bootstrapped', NULL, NULL, NULL, NULL, ?) "
            "ON CONFLICT(id) DO NOTHING",
            (now,),
        )
        self._invalidate_stale_readiness(connection)

    def _bind_mint_identity(self, connection) -> None:
        expected = {
            "keyset_id": self.keyset.id,
            "keyset_fingerprint": self.keyset.fingerprint,
            "protocol_unit": self.keyset.unit,
        }
        existing = {
            row["key"]: row["value"]
            for row in connection.execute(
                "SELECT key, value FROM mint_metadata "
                "WHERE key IN ('keyset_id', 'keyset_fingerprint', 'protocol_unit')"
            )
        }
        if not existing:
            prior_quote = connection.execute(
                "SELECT keyset_id, unit FROM mint_quotes LIMIT 1"
            ).fetchone()
            if prior_quote is not None and (
                prior_quote["keyset_id"] != self.keyset.id
                or prior_quote["unit"] != self.keyset.unit
            ):
                raise RuntimeError(
                    "existing Clear database belongs to a different keyset currency"
                )
            connection.executemany(
                "INSERT INTO mint_metadata(key, value) VALUES (?, ?)",
                expected.items(),
            )
            return
        if existing != expected:
            raise RuntimeError(
                "configured keyset does not match the currency bound to this database"
            )

    def _bind_mint_service_identity(self, connection) -> None:
        row = connection.execute(
            "SELECT value FROM mint_metadata WHERE key = 'mint_service_npub'"
        ).fetchone()
        recorded_npub = row["value"] if row is not None else None
        if recorded_npub is None:
            if self.mint_service_npub is not None:
                connection.execute(
                    "INSERT INTO mint_metadata(key, value) VALUES (?, ?)",
                    ("mint_service_npub", self.mint_service_npub),
                )
            return
        if self.mint_service_npub is None:
            raise RuntimeError(
                "CLEAR_MINT_SERVICE_NSEC is required for the service identity "
                f"bound to this database ({recorded_npub})"
            )
        if recorded_npub != self.mint_service_npub:
            raise RuntimeError(
                "configured mint service identity does not match the identity "
                f"bound to this database ({recorded_npub})"
            )

    def service_commissioning_status(self) -> dict:
        if self.mint_service_npub is None:
            return {
                "state": "not-configured",
                "operator_npub": None,
                "request_event": None,
                "attestation_event": None,
                "descriptor_event": None,
            }
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM service_commissioning WHERE id = 1"
            ).fetchone()
        if row is None:
            return {
                "state": "bootstrapped",
                "operator_npub": None,
                "request_event": None,
                "attestation_event": None,
                "descriptor_event": None,
            }
        return {
            "state": row["state"],
            "operator_npub": row["operator_npub"],
            "request_event": (
                json.loads(row["request_event"]) if row["request_event"] else None
            ),
            "attestation_event": (
                json.loads(row["attestation_event"])
                if row["attestation_event"]
                else None
            ),
            "descriptor_event": (
                json.loads(row["descriptor_event"])
                if row["descriptor_event"]
                else None
            ),
        }

    def save_service_commissioning_request(
        self,
        request_event: dict,
        *,
        operator_npub: str,
    ) -> dict:
        now = self._now()
        encoded = json.dumps(request_event, sort_keys=True, separators=(",", ":"))
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, operator_npub, request_event "
                "FROM service_commissioning WHERE id = 1"
            ).fetchone()
            if row is not None and row["state"] == "commissioned":
                raise ClearError("Clear service is already commissioned")
            connection.execute(
                """
                INSERT INTO service_commissioning(
                    id, state, operator_npub, request_event,
                    attestation_event, descriptor_event, updated_at
                ) VALUES (1, 'commissioning-pending', ?, ?, NULL, NULL, ?)
                ON CONFLICT(id) DO UPDATE SET
                    state = excluded.state,
                    operator_npub = excluded.operator_npub,
                    request_event = excluded.request_event,
                    attestation_event = NULL,
                    descriptor_event = NULL,
                    updated_at = excluded.updated_at
                """,
                (operator_npub, encoded, now),
            )
        return self.service_commissioning_status()

    def commission_service(
        self,
        *,
        operator_npub: str,
        attestation_event: dict,
        descriptor_event: dict,
    ) -> dict:
        now = self._now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, request_event FROM service_commissioning WHERE id = 1"
            ).fetchone()
            if row is None or row["request_event"] is None:
                raise ClearError("no service commissioning request is pending")
            connection.execute(
                """
                UPDATE service_commissioning
                SET state = 'commissioned', operator_npub = ?,
                    attestation_event = ?, descriptor_event = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    operator_npub,
                    json.dumps(
                        attestation_event,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    json.dumps(
                        descriptor_event,
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    now,
                ),
            )
        return self.service_commissioning_status()

    @staticmethod
    def _normalize_npub(npub: str) -> str:
        normalized = npub.strip()
        if not normalized:
            raise ClearError("treasurer npub must not be empty")
        if normalized.lower().startswith("nsec"):
            raise ClearError("treasurer nsec must never be submitted to the mint")
        is_hex_pubkey = (
            len(normalized) == 64
            and all(c in "0123456789abcdefABCDEF" for c in normalized)
        )
        if not (
            normalized.lower().startswith("npub")
            or is_hex_pubkey
        ):
            raise ClearError("treasurer must be an npub or 32-byte hex public key")
        return normalized

    def _ensure_legacy_cmu(self, connection) -> None:
        now = self._now()
        connection.execute(
            """
            INSERT INTO cmus(
                keyset_id, unit, fingerprint, status, friendly_name,
                friendly_unit_alias, treasurer_npub, material_kind,
                encrypted_secret, public_keys, max_order, created_at, activated_at
            )
            VALUES (
                ?, ?, ?, 'active', NULL, NULL, NULL, 'legacy-derived-v1', NULL,
                ?, ?, ?, ?
            ) ON CONFLICT DO NOTHING
            """,
            (
                self.keyset.id,
                self.keyset.unit,
                self.keyset.fingerprint,
                json.dumps(self.keyset.public_keys, sort_keys=True),
                len(self.keyset.public_keys) - 1,
                now,
                now,
            ),
        )

    def _ensure_legacy_cmu_display_metadata(self, connection) -> None:
        connection.execute(
            """
            UPDATE cmus
            SET
                friendly_name = COALESCE(friendly_name, ?),
                friendly_unit_alias = COALESCE(friendly_unit_alias, ?)
            WHERE keyset_id = ?
            """,
            (
                self.legacy_friendly_name,
                self.legacy_friendly_unit_alias,
                self.keyset.id,
            ),
        )

    def _load_persisted_keysets(self, connection) -> None:
        keysets = {self.keyset.id: self.keyset}
        order = [self.keyset.id]
        rows = connection.execute(
            "SELECT * FROM cmus WHERE keyset_id != ? ORDER BY created_at, keyset_id",
            (self.keyset.id,),
        ).fetchall()
        for row in rows:
            if row["material_kind"] not in {
                "random-encrypted-v1",
                "commissioning-random-encrypted-v1",
            }:
                raise RuntimeError(
                    f"unsupported keyset material: {row['material_kind']}"
                )
            if not row["encrypted_secret"]:
                raise RuntimeError(
                    f"missing encrypted secret for keyset {row['keyset_id']}"
                )
            secret = self._decrypt_keyset_secret(row["encrypted_secret"])
            keyset = Keyset(secret, max_order=row["max_order"])
            if (
                keyset.id != row["keyset_id"]
                or keyset.unit != row["unit"]
                or keyset.fingerprint != row["fingerprint"]
            ):
                raise RuntimeError(
                    f"persisted keyset identity mismatch: {row['keyset_id']}"
                )
            keysets[keyset.id] = keyset
            order.append(keyset.id)
        self.keysets = keysets
        self.keyset_order = order

    def _encryption_key(self) -> bytes:
        if not self.key_encryption_key:
            raise RuntimeError("key encryption key is required for random keysets")
        material = self.key_encryption_key
        return hashlib.sha256(f"clear-key-encryption-v1:{material}".encode()).digest()

    def _encrypt_keyset_secret(self, secret: str) -> str:
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(self._encryption_key()).encrypt(
            nonce,
            secret.encode(),
            b"clear-random-keyset-secret-v1",
        )
        return json.dumps(
            {
                "format": "aes-256-gcm",
                "key_version": "clear-key-encryption-v1",
                "nonce": nonce.hex(),
                "ciphertext": ciphertext.hex(),
            },
            sort_keys=True,
        )

    def _decrypt_keyset_secret(self, payload: str) -> str:
        data = json.loads(payload)
        if data.get("format") != "aes-256-gcm":
            raise RuntimeError("unsupported encrypted keyset secret format")
        plaintext = AESGCM(self._encryption_key()).decrypt(
            bytes.fromhex(data["nonce"]),
            bytes.fromhex(data["ciphertext"]),
            b"clear-random-keyset-secret-v1",
        )
        return plaintext.decode()

    def _keyset_for_unit(
        self,
        unit: str,
        *,
        allow_commissioning: bool = False,
        connection,
    ) -> Keyset:
        keyset = self._find_keyset_for_unit(unit)
        if keyset is None:
            self._load_persisted_keysets(connection)
            keyset = self._find_keyset_for_unit(unit)
        if keyset is None:
            raise ClearError("quote unit is not issued by this Clear mint")
        row = connection.execute(
            "SELECT status FROM cmus WHERE keyset_id = ?", (keyset.id,)
        ).fetchone()
        status = row["status"] if row else None
        if status != "active" and not (
            allow_commissioning and status == "commissioning"
        ):
            raise ClearError("quote unit is not active")
        return keyset

    def _find_keyset_for_unit(self, unit: str) -> Keyset | None:
        for keyset in self.keysets.values():
            if keyset.unit == unit:
                return keyset
        return None

    def _keyset_response(
        self,
        keyset: Keyset,
        *,
        include_keys: bool,
        cmu_row=None,
    ) -> dict:
        status = (
            cmu_row["status"] if cmu_row is not None else self._cmu_status(keyset.id)
        )
        response = {
            "id": keyset.id,
            "unit": keyset.unit,
            "active": status == "active",
            "input_fee_ppk": 0,
            "final_expiry": None,
        }
        if include_keys:
            response["keys"] = {
                str(amount): key for amount, key in keyset.public_keys.items()
            }
        metadata = (
            self._cmu_keyset_metadata_from_row(cmu_row)
            if cmu_row is not None
            else self._cmu_keyset_metadata(keyset.id)
        )
        response.update(metadata)
        return response

    @staticmethod
    def _ensure_cmu_columns(connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(cmus)").fetchall()
        }
        if "friendly_unit_alias" not in columns:
            connection.execute("ALTER TABLE cmus ADD COLUMN friendly_unit_alias TEXT")
        if "description" not in columns:
            connection.execute(
                "ALTER TABLE cmus ADD COLUMN description TEXT NOT NULL DEFAULT ''"
            )
        if "public_listing" not in columns:
            connection.execute(
                "ALTER TABLE cmus ADD COLUMN public_listing INTEGER "
                "NOT NULL DEFAULT 1"
            )

    @staticmethod
    def _ensure_indexes(connection) -> None:
        connection.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_audit_log_keyset_action
                ON audit_log(keyset_id, action);
            CREATE INDEX IF NOT EXISTS idx_signed_outputs_keyset_operation
                ON signed_outputs(keyset_id, operation);
            CREATE INDEX IF NOT EXISTS idx_spent_proofs_keyset_reason
                ON spent_proofs(keyset_id, reason);
            CREATE INDEX IF NOT EXISTS idx_mint_quotes_keyset
                ON mint_quotes(keyset_id);
            CREATE INDEX IF NOT EXISTS idx_treasurer_grants_npub_status
                ON treasurer_grants(npub, status);
            CREATE INDEX IF NOT EXISTS idx_treasurer_grants_status_created
                ON treasurer_grants(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_treasurer_grants_npub_keyset
                ON treasurer_grants(npub, keyset_id);
            CREATE INDEX IF NOT EXISTS idx_cmus_treasurer_status
                ON cmus(treasurer_npub, status);
            CREATE INDEX IF NOT EXISTS idx_cmus_status_public_listing
                ON cmus(status, public_listing);
            CREATE INDEX IF NOT EXISTS idx_commissioning_verifications_status
                ON commissioning_verifications(status);
            CREATE INDEX IF NOT EXISTS idx_treasury_nonces_pubkey_action
                ON treasury_nonces(pubkey, action);
            """
        )

    def _cmu_keyset_metadata(self, keyset_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT friendly_name, friendly_unit_alias, treasurer_npub,
                    material_kind, public_listing
                FROM cmus WHERE keyset_id = ?
                """,
                (keyset_id,),
            ).fetchone()
        return self._cmu_keyset_metadata_from_row(row)

    @staticmethod
    def _cmu_keyset_metadata_from_row(row) -> dict:
        if row is None:
            return {
                "friendly_name": None,
                "friendly_alias": None,
                "friendly_unit_alias": None,
                "authority": "operator",
                "treasurer_npub": None,
                "public_listing": True,
            }
        authority = (
            "authorized-treasury"
            if row["treasurer_npub"] is not None
            or row["material_kind"] == "random-encrypted-v1"
            else "operator"
        )
        return {
            "friendly_name": row["friendly_name"],
            "friendly_alias": row["friendly_name"],
            "friendly_unit_alias": row["friendly_unit_alias"],
            "authority": authority,
            "treasurer_npub": row["treasurer_npub"],
            "public_listing": bool(row["public_listing"]),
        }

    def _cmu_status(self, keyset_id: str) -> str:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT status FROM cmus WHERE keyset_id = ?", (keyset_id,)
            ).fetchone()
        return row["status"] if row is not None else "active"

    def keyset_responses(self, *, include_keys: bool) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT keyset_id, status, friendly_name, friendly_unit_alias,
                    treasurer_npub, material_kind, public_listing
                FROM cmus ORDER BY created_at, keyset_id
                """
            ).fetchall()
            if any(row["keyset_id"] not in self.keysets for row in rows):
                self._load_persisted_keysets(connection)
        cmu_rows = {row["keyset_id"]: row for row in rows}
        return [
            self._keyset_response(
                self.keysets[keyset_id],
                include_keys=include_keys,
                cmu_row=cmu_rows.get(keyset_id),
            )
            for keyset_id in self.keyset_order
            if keyset_id in self.keysets
        ]

    def keyset_response(self, keyset_id: str, *, include_keys: bool) -> dict:
        with self._connection() as connection:
            keyset = self.keysets.get(keyset_id)
            if keyset is None:
                self._load_persisted_keysets(connection)
                keyset = self.keysets.get(keyset_id)
            if keyset is None:
                raise ClearError("keyset not found")
            cmu_row = connection.execute(
                """
                SELECT keyset_id, status, friendly_name, friendly_unit_alias,
                    treasurer_npub, material_kind, public_listing
                FROM cmus WHERE keyset_id = ?
                """,
                (keyset_id,),
            ).fetchone()
        return self._keyset_response(
            keyset,
            include_keys=include_keys,
            cmu_row=cmu_row,
        )

    @staticmethod
    def _configure_sqlite_database(connection) -> None:
        connection.execute("PRAGMA journal_mode = WAL")

    @contextmanager
    def _connection(self):
        if self.postgres_url is not None:
            from clear.postgres import session

            with session(self.postgres_url, write=False) as connection:
                yield connection
            return
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
        except Exception:
            connection.rollback()
            raise
        else:
            connection.commit()
        finally:
            connection.close()

    @contextmanager
    def _transaction(self):
        if self.postgres_url is not None:
            from clear.postgres import session

            with session(self.postgres_url, write=True) as connection:
                yield connection
            return
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    @staticmethod
    def _now(previous: int | None = None) -> int:
        current = int(time.time())
        return max(current, (previous or 0) + 1)

    def create_quote(
        self,
        amount: int,
        unit: str,
        memo: str | None,
        *,
        allow_commissioning: bool = False,
    ) -> dict:
        quote_id = str(uuid.uuid4())
        now = self._now()
        with self._transaction() as connection:
            keyset = self._keyset_for_unit(
                unit, allow_commissioning=allow_commissioning, connection=connection
            )
            connection.execute(
                "INSERT INTO mint_quotes VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?)",
                (quote_id, keyset.id, unit, amount, memo, now, now),
            )
        return self.get_quote(quote_id)

    def authorize_quote(self, quote_id: str) -> dict:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM mint_quotes WHERE id = ?", (quote_id,)
            ).fetchone()
            if row is None:
                raise ClearError("quote not found")
            updated_at = self._now(row["updated_at"])
            connection.execute(
                "UPDATE mint_quotes SET amount_paid = amount_requested, updated_at = ? "
                "WHERE id = ?",
                (updated_at, quote_id),
            )
            self._audit(
                connection,
                "authorize",
                row["amount_requested"],
                quote_id,
                row["keyset_id"],
            )
        return self.get_quote(quote_id)

    def get_quote(self, quote_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM mint_quotes WHERE id = ?", (quote_id,)
            ).fetchone()
        if row is None:
            raise ClearError("quote not found")
        return {
            "quote": row["id"],
            "request": f"clear:{row['id']}",
            "unit": row["unit"],
            "method": "clear",
            "amount_paid": row["amount_paid"],
            "amount_issued": row["amount_issued"],
            "updated_at": row["updated_at"],
            "memo": row["memo"],
        }

    def issue(self, quote_id: str, outputs: list[BlindedMessage]) -> list[dict]:
        canonical = json.dumps(
            [output.model_dump(by_alias=True) for output in outputs],
            sort_keys=True,
            separators=(",", ":"),
        )
        request_hash = hashlib.sha256(f"{quote_id}:{canonical}".encode()).hexdigest()
        with self._transaction() as connection:
            prior = connection.execute(
                "SELECT quote_id, signatures FROM issue_batches WHERE request_hash = ?",
                (request_hash,),
            ).fetchone()
            if prior is not None:
                if prior["quote_id"] != quote_id:
                    raise ClearError("issuance request collision")
                return json.loads(prior["signatures"])

            quote = connection.execute(
                "SELECT * FROM mint_quotes WHERE id = ?", (quote_id,)
            ).fetchone()
            if quote is None:
                raise ClearError("quote not found")
            keyset = self.keysets.get(quote["keyset_id"])
            if keyset is None:
                self._load_persisted_keysets(connection)
                keyset = self.keysets.get(quote["keyset_id"])
            if keyset is None:
                raise ClearError("quote keyset is not available")
            self._validate_outputs(outputs, keyset)
            amount = sum(output.amount for output in outputs)
            available = quote["amount_paid"] - quote["amount_issued"]
            if amount > available:
                raise ClearError("outputs exceed the authorized quote amount")
            signatures = self._sign_outputs(
                connection,
                outputs,
                keyset,
                operation=f"issue:{quote_id}",
            )
            updated_at = self._now(quote["updated_at"])
            connection.execute(
                "UPDATE mint_quotes SET amount_issued = amount_issued + ?, "
                "updated_at = ? WHERE id = ?",
                (amount, updated_at, quote_id),
            )
            connection.execute(
                "INSERT INTO issue_batches VALUES (?, ?, ?, ?)",
                (request_hash, quote_id, amount, json.dumps(signatures)),
            )
            self._audit(connection, "issue", amount, quote_id, quote["keyset_id"])
            return signatures

    def swap(self, inputs: list[Proof], outputs: list[BlindedMessage]) -> list[dict]:
        input_keyset = self._single_input_keyset(inputs)
        self._validate_outputs(outputs, input_keyset)
        verified = self._verify_inputs(inputs, input_keyset)
        amount = self._swap_amount(verified, outputs)
        with self._transaction() as connection:
            return self._commit_swap(
                connection, verified, outputs, input_keyset, amount
            )

    @staticmethod
    def _swap_amount(verified, outputs):
        amount = sum(proof.amount for proof, _ in verified)
        if amount != sum(output.amount for output in outputs):
            raise ClearError("input and output amounts must be equal")
        return amount

    def _commit_swap(self, connection, verified, outputs, keyset, amount):
        """Spend and sign inside the caller's transaction, including any receipt."""
        self._ensure_unspent(connection, verified)
        self._spend(connection, verified, "swap", keyset.id)
        signatures = self._sign_outputs(connection, outputs, keyset, operation="swap")
        self._audit(connection, "swap", amount, None, keyset.id)
        return signatures

    def retire(self, inputs: list[Proof], memo: str | None) -> dict:
        keyset = self._single_input_keyset(inputs)
        verified = self._verify_inputs(inputs, keyset)
        amount = sum(proof.amount for proof, _ in verified)
        with self._transaction() as connection:
            self._ensure_unspent(connection, verified)
            self._spend(connection, verified, "retire", keyset.id)
            self._audit(connection, "retire", amount, memo, keyset.id)
        return {"amount": amount, "unit": keyset.unit}

    def restore(self, outputs: list[RestoreOutput]) -> dict:
        """NUT-09 lookup against one snapshot of previously committed outputs."""
        points = [output.blinded_secret for output in outputs]
        placeholders = ",".join("?" for _ in points)
        with self._connection() as connection:
            rows = {
                row["b_"]: row
                for row in connection.execute(
                    "SELECT b_, keyset_id, amount, c_ FROM signed_outputs "
                    f"WHERE b_ IN ({placeholders})",
                    points,
                )
            }
        matched = []
        signatures = []
        for output in outputs:
            row = rows.get(output.blinded_secret)
            if row is None or row["keyset_id"] != output.id:
                continue
            if output.amount not in (0, row["amount"]):
                continue
            terms = {"id": row["keyset_id"], "amount": row["amount"]}
            matched.append({**terms, "B_": row["b_"]})
            signatures.append({**terms, "C_": row["c_"]})
        return {"outputs": matched, "signatures": signatures}

    def states(self, ys: list[str]) -> list[dict]:
        if not ys:
            return []
        placeholders = ",".join("?" for _ in ys)
        with self._connection() as connection:
            spent = {
                row["y"]
                for row in connection.execute(
                    f"SELECT y FROM spent_proofs WHERE y IN ({placeholders})",
                    ys,
                )
            }
        return [
            {"Y": y, "state": "SPENT" if y in spent else "UNSPENT", "witness": None}
            for y in ys
        ]

    def _invalidate_stale_readiness(self, connection) -> None:
        state = connection.execute(
            "SELECT * FROM treasury_state WHERE id = 1"
        ).fetchone()
        if state is None or not state["verification_id"]:
            return
        verification = connection.execute(
            "SELECT * FROM commissioning_verifications WHERE id = ?",
            (state["verification_id"],),
        ).fetchone()
        if (
            verification is None
            or verification["status"] != "successful"
            or verification["configuration_fingerprint"]
            != self.configuration_fingerprint
        ):
            connection.execute(
                "UPDATE treasury_state SET enabled = 0, "
                "reason = 'verification invalidated by configuration change', "
                "updated_at = ? WHERE id = 1",
                (self._now(state["updated_at"]),),
            )

    @staticmethod
    def _verification_response(row) -> dict | None:
        if row is None:
            return None
        return {
            "id": row["id"],
            "profile_version": row["profile_version"],
            "status": row["status"],
            "configuration_fingerprint": row["configuration_fingerprint"],
            "software_version": row["software_version"],
            "schema_version": row["schema_version"],
            "keyset_id": row["keyset_id"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "issued": row["issued"],
            "retired": row["retired"],
            "evidence": json.loads(row["evidence"]) if row["evidence"] else None,
            "failure_reason": row["failure_reason"],
        }

    def commissioning_status(self) -> dict:
        with self._connection() as connection:
            return self._commissioning_status(connection)

    def _commissioning_status(self, connection) -> dict:
        state = connection.execute(
            "SELECT * FROM treasury_state WHERE id = 1"
        ).fetchone()
        ordering = "verification_order" if self.postgres_url is not None else "rowid"
        latest = connection.execute(
            "SELECT * FROM commissioning_verifications "
            f"ORDER BY {ordering} DESC LIMIT 1"
        ).fetchone()
        verification = self._verification_response(latest)
        current = bool(
            verification
            and verification["status"] == "successful"
            and verification["configuration_fingerprint"]
            == self.configuration_fingerprint
        )
        enabled = bool(state["enabled"]) and current
        if enabled:
            lifecycle = "treasury-enabled"
        elif verification is None:
            lifecycle = "bootstrapped"
        elif verification["status"] == "in-progress":
            lifecycle = "verification-in-progress"
        elif verification["status"] == "failed":
            lifecycle = "verification-failed"
        elif current:
            lifecycle = "root-verified"
        else:
            lifecycle = "verification-required"
        return {
            "lifecycle": lifecycle,
            "configuration_fingerprint": self.configuration_fingerprint,
            "verification_current": current,
            "treasury_enabled": enabled,
            "treasury_reason": state["reason"],
            "treasury_updated_at": state["updated_at"],
            "verification": verification,
        }

    def begin_commissioning_verification(self) -> dict:
        keyset, secret = Keyset.random(max_order=len(self.keyset.public_keys) - 1)
        encrypted_secret = self._encrypt_keyset_secret(secret)
        verification_id = str(uuid.uuid4())
        now = self._now()
        with self._transaction() as connection:
            connection.execute(
                "UPDATE commissioning_verifications SET status = 'failed', "
                "completed_at = ?, failure_reason = 'superseded after interruption' "
                "WHERE status = 'in-progress'",
                (now,),
            )
            connection.execute(
                """
                INSERT INTO cmus(
                    keyset_id, unit, fingerprint, status, friendly_name,
                    friendly_unit_alias, treasurer_npub, material_kind,
                    encrypted_secret, public_keys, max_order, created_at,
                    activated_at
                ) VALUES (?, ?, ?, 'commissioning', ?, ?, NULL, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    keyset.id,
                    keyset.unit,
                    keyset.fingerprint,
                    "Clear commissioning verification",
                    "test units",
                    "commissioning-random-encrypted-v1",
                    encrypted_secret,
                    json.dumps(keyset.public_keys, sort_keys=True),
                    len(keyset.public_keys) - 1,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO commissioning_verifications(
                    id, profile_version, status, configuration_fingerprint,
                    software_version, schema_version, keyset_id, started_at
                ) VALUES (?, ?, 'in-progress', ?, ?, ?, ?, ?)
                """,
                (
                    verification_id,
                    COMMISSIONING_PROFILE_VERSION,
                    self.configuration_fingerprint,
                    self.software_version,
                    SCHEMA_VERSION,
                    keyset.id,
                    now,
                ),
            )
            connection.execute(
                "UPDATE treasury_state SET enabled = 0, verification_id = NULL, "
                "reason = 'verification in progress', updated_at = ? WHERE id = 1",
                (now,),
            )
            self._audit(
                connection,
                "commissioning:start",
                0,
                verification_id,
                keyset.id,
            )
        self.keysets[keyset.id] = keyset
        self.keyset_order.append(keyset.id)
        return {
            "id": verification_id,
            "keyset_id": keyset.id,
            "unit": keyset.unit,
        }

    def complete_commissioning_verification(
        self,
        verification_id: str,
        *,
        evidence: dict,
        expected_amount: int,
    ) -> dict:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM commissioning_verifications WHERE id = ?",
                (verification_id,),
            ).fetchone()
            if row is None or row["status"] != "in-progress":
                raise ClearError("commissioning verification is not in progress")
            summary = self._summary_for_keyset_id(connection, row["keyset_id"])
            if (
                summary["issued"] != expected_amount
                or summary["retired"] != expected_amount
                or summary["outstanding"] != 0
            ):
                raise ClearError("commissioning supply did not reconcile")
            checks = evidence.get("checks", []) if evidence else []
            if not checks or not all(
                check.get("passed") is True for check in checks
            ):
                raise ClearError("commissioning evidence contains a failed check")
            completed_at = self._now(row["started_at"])
            connection.execute(
                "UPDATE commissioning_verifications SET status = 'successful', "
                "completed_at = ?, issued = ?, retired = ?, evidence = ?, "
                "failure_reason = NULL WHERE id = ?",
                (
                    completed_at,
                    summary["issued"],
                    summary["retired"],
                    json.dumps(evidence, sort_keys=True, separators=(",", ":")),
                    verification_id,
                ),
            )
            connection.execute(
                "UPDATE treasury_state SET enabled = 0, verification_id = ?, "
                "reason = 'verified; explicit enablement required', updated_at = ? "
                "WHERE id = 1",
                (verification_id, completed_at),
            )
            self._audit(
                connection,
                "commissioning:verified",
                0,
                verification_id,
                row["keyset_id"],
            )
        return self.commissioning_status()

    def fail_commissioning_verification(
        self,
        verification_id: str,
        reason: str,
    ) -> None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM commissioning_verifications WHERE id = ?",
                (verification_id,),
            ).fetchone()
            if row is None or row["status"] != "in-progress":
                return
            completed_at = self._now(row["started_at"])
            connection.execute(
                "UPDATE commissioning_verifications SET status = 'failed', "
                "completed_at = ?, failure_reason = ? WHERE id = ?",
                (completed_at, reason, verification_id),
            )
            connection.execute(
                "UPDATE treasury_state SET enabled = 0, verification_id = NULL, "
                "reason = 'verification failed', updated_at = ? WHERE id = 1",
                (completed_at,),
            )
            self._audit(
                connection,
                "commissioning:failed",
                0,
                verification_id,
                row["keyset_id"],
            )

    def commissioning_keyset_persists(self, keyset_id: str) -> bool:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ?",
                (keyset_id,),
            ).fetchone()
        if row is None or not row["encrypted_secret"]:
            return False
        secret = self._decrypt_keyset_secret(row["encrypted_secret"])
        restored = Keyset(secret, max_order=row["max_order"])
        return restored.id == keyset_id and restored.unit == row["unit"]

    def audit_actions(self, keyset_id: str) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT action FROM audit_log WHERE keyset_id = ? ORDER BY id",
                (keyset_id,),
            ).fetchall()
        return [row["action"] for row in rows]

    def require_treasury_enabled(self, connection=None) -> None:
        status = (
            self.commissioning_status()
            if connection is None
            else self._commissioning_status(connection)
        )
        if not status["treasury_enabled"]:
            raise ClearError(
                "treasury operations are disabled; complete root verification "
                "and explicitly enable treasury operations"
            )

    def enable_treasury(self) -> dict:
        with self._transaction() as connection:
            status = self._commissioning_status(connection)
            verification = status["verification"]
            if not status["verification_current"] or verification is None:
                raise ClearError("a current successful root verification is required")
            now = self._now(status["treasury_updated_at"])
            connection.execute(
                "UPDATE treasury_state SET enabled = 1, verification_id = ?, "
                "reason = 'enabled by root operator', updated_at = ? WHERE id = 1",
                (verification["id"], now),
            )
            self._audit(
                connection,
                "treasury:enable",
                0,
                verification["id"],
                verification["keyset_id"],
            )
        return self.commissioning_status()

    def disable_treasury(self, reason: str) -> dict:
        normalized = reason.strip()
        if not normalized:
            raise ClearError("treasury disable reason must not be empty")
        with self._transaction() as connection:
            status = self._commissioning_status(connection)
            now = self._now(status["treasury_updated_at"])
            verification = status["verification"]
            connection.execute(
                "UPDATE treasury_state SET enabled = 0, reason = ?, updated_at = ? "
                "WHERE id = 1",
                (normalized, now),
            )
            self._audit(
                connection,
                "treasury:disable",
                0,
                normalized,
                verification["keyset_id"] if verification else self.keyset.id,
            )
        return self.commissioning_status()

    def summary(self) -> dict:
        with self._connection() as connection:
            return self._summary_for_keyset_id(connection, self.keyset.id)

    def summary_for_keyset(self, keyset_id: str) -> dict:
        with self._connection() as connection:
            return self._summary_for_keyset_id(connection, keyset_id)

    def metrics(self, keyset_id: str | None = None) -> dict:
        with self._connection() as connection:
            if keyset_id is None:
                rows = connection.execute(
                    "SELECT * FROM cmus ORDER BY created_at, keyset_id"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM cmus WHERE keyset_id = ?",
                    (keyset_id,),
                ).fetchall()
                if not rows:
                    raise ClearError("CMU not found")
            cmus = [self._metrics_for_cmu(connection, row) for row in rows]

        aggregate = {
            "issued": sum(cmu["supply"]["issued"] for cmu in cmus),
            "retired": sum(cmu["supply"]["retired"] for cmu in cmus),
            "outstanding": sum(cmu["supply"]["outstanding"] for cmu in cmus),
            "signed_outputs_amount": sum(
                cmu["proof_state"]["signed_outputs_amount"] for cmu in cmus
            ),
            "spent_proofs_amount": sum(
                cmu["proof_state"]["spent_proofs_amount"] for cmu in cmus
            ),
            "unspent_signed_outputs_estimate": sum(
                cmu["proof_state"]["unspent_signed_outputs_estimate"]
                for cmu in cmus
            ),
        }
        return {
            "methodology": {
                "supply": (
                    "Issued, retired, and outstanding amounts are policy-aware "
                    "audit totals by exact CMU."
                ),
                "proof_state": (
                    "Proof-state amounts are operational estimates from signed "
                    "outputs and spent proofs; swaps create replacement outputs "
                    "without increasing issued supply."
                ),
                "quotes": (
                    "Quote totals describe the issuance authorization pipeline "
                    "for this mint database."
                ),
            },
            "aggregate": aggregate,
            "cmus": cmus,
        }

    @staticmethod
    def _summary_for_keyset_id(connection, keyset_id: str) -> dict:
        cmu = connection.execute(
            "SELECT unit, keyset_id FROM cmus WHERE keyset_id = ?",
            (keyset_id,),
        ).fetchone()
        if cmu is None:
            raise ClearError("CMU not found")
        rows = connection.execute(
            "SELECT action, COALESCE(SUM(amount), 0) amount FROM audit_log "
            "WHERE keyset_id = ? GROUP BY action",
            (keyset_id,),
        ).fetchall()
        totals = {row["action"]: row["amount"] for row in rows}
        issued = totals.get("issue", 0)
        retired = totals.get("retire", 0)
        circulating = issued - retired
        return {
            "unit": cmu["unit"],
            "keyset_id": cmu["keyset_id"],
            "issued": issued,
            "retired": retired,
            "circulating": circulating,
            "outstanding": circulating,
        }

    @classmethod
    def _metrics_for_cmu(cls, connection, cmu) -> dict:
        summary = cls._summary_for_keyset_id(connection, cmu["keyset_id"])
        audit_totals = cls._amount_count_by(
            connection,
            "audit_log",
            "action",
            "keyset_id = ?",
            (cmu["keyset_id"],),
        )
        spent_by_reason = cls._amount_count_by(
            connection,
            "spent_proofs",
            "reason",
            "keyset_id = ?",
            (cmu["keyset_id"],),
        )
        signed_by_operation = cls._signed_output_metrics(
            connection,
            cmu["keyset_id"],
        )
        quote_totals = cls._quote_metrics(connection, cmu["keyset_id"])
        signed_outputs_amount = sum(
            item["amount"] for item in signed_by_operation.values()
        )
        signed_outputs_count = sum(
            item["count"] for item in signed_by_operation.values()
        )
        spent_proofs_amount = sum(item["amount"] for item in spent_by_reason.values())
        spent_proofs_count = sum(item["count"] for item in spent_by_reason.values())
        return {
            "unit": cmu["unit"],
            "keyset_id": cmu["keyset_id"],
            "keyset_fingerprint": cmu["fingerprint"],
            "status": cmu["status"],
            "friendly_name": cmu["friendly_name"],
            "friendly_unit_alias": cmu["friendly_unit_alias"],
            "public_listing": bool(cmu["public_listing"]),
            "description": cmu["description"],
            "treasurer_npub": cmu["treasurer_npub"],
            "material_kind": cmu["material_kind"],
            "created_at": cmu["created_at"],
            "activated_at": cmu["activated_at"],
            "supply": {
                "issued": summary["issued"],
                "retired": summary["retired"],
                "outstanding": summary["outstanding"],
            },
            "activity": {"audit_actions": audit_totals},
            "quotes": quote_totals,
            "proof_state": {
                "signed_outputs_amount": signed_outputs_amount,
                "signed_outputs_count": signed_outputs_count,
                "spent_proofs_amount": spent_proofs_amount,
                "spent_proofs_count": spent_proofs_count,
                "unspent_signed_outputs_estimate": (
                    signed_outputs_amount - spent_proofs_amount
                ),
                "signed_outputs_by_operation": signed_by_operation,
                "spent_proofs_by_reason": spent_by_reason,
            },
        }

    @staticmethod
    def _amount_count_by(
        connection,
        table: str,
        label_column: str,
        where_clause: str,
        parameters: tuple,
    ) -> dict:
        rows = connection.execute(
            f"SELECT {label_column} label, COALESCE(SUM(amount), 0) amount, "
            f"COUNT(*) count FROM {table} WHERE {where_clause} GROUP BY {label_column}",
            parameters,
        ).fetchall()
        return {
            row["label"]: {"amount": row["amount"], "count": row["count"]}
            for row in rows
        }

    @staticmethod
    def _signed_output_metrics(connection, keyset_id: str) -> dict:
        rows = connection.execute(
            """
            SELECT
              CASE
                WHEN operation LIKE 'issue:%' THEN 'issue'
                ELSE operation
              END operation_family,
              COALESCE(SUM(amount), 0) amount,
              COUNT(*) count
            FROM signed_outputs
            WHERE keyset_id = ?
            GROUP BY operation_family
            """,
            (keyset_id,),
        ).fetchall()
        return {
            row["operation_family"]: {
                "amount": row["amount"],
                "count": row["count"],
            }
            for row in rows
        }

    @staticmethod
    def _quote_metrics(connection, keyset_id: str) -> dict:
        row = connection.execute(
            """
            SELECT
              COALESCE(SUM(amount_requested), 0) requested,
              COALESCE(SUM(amount_paid), 0) authorized,
              COALESCE(SUM(amount_issued), 0) issued,
              COUNT(*) count
            FROM mint_quotes
            WHERE keyset_id = ?
            """,
            (keyset_id,),
        ).fetchone()
        requested = row["requested"] if row is not None else 0
        authorized = row["authorized"] if row is not None else 0
        issued = row["issued"] if row is not None else 0
        return {
            "count": row["count"] if row is not None else 0,
            "requested": requested,
            "authorized": authorized,
            "issued": issued,
            "authorized_unissued": authorized - issued,
            "requested_unauthorized": requested - authorized,
        }

    def _active_cmu_for_treasury_pubkey(
        self,
        connection,
        pubkey: str,
        keyset_id: str | None = None,
    ):
        rows = connection.execute(
            """
            SELECT c.* FROM cmus c
            JOIN treasurers t ON t.npub = c.treasurer_npub
            WHERE t.status = 'active'
              AND c.status = 'active'
              AND (CAST(? AS TEXT) IS NULL OR c.keyset_id = ?)
            ORDER BY c.created_at, c.keyset_id
            """,
            (keyset_id, keyset_id),
        ).fetchall()
        matches = [
            row
            for row in rows
            if self._grant_matches_pubkey(row["treasurer_npub"], pubkey)
        ]
        if not matches:
            if keyset_id is not None:
                raise ClearError("treasurer does not control requested CMU")
            raise ClearError("treasurer does not control an active CMU")
        if len(matches) > 1:
            raise ClearError(
                "treasurer controls multiple active CMUs; keyset_id is required"
            )
        return matches[0]

    @staticmethod
    def _record_treasury_nonce(
        connection,
        *,
        nonce: str,
        pubkey: str,
        action: str,
        now: int,
    ) -> None:
        if connection.execute(
            "SELECT 1 FROM treasury_nonces WHERE nonce = ?",
            (nonce,),
        ).fetchone():
            raise ClearError("treasury request nonce has already been used")
        connection.execute(
            "INSERT INTO treasury_nonces VALUES (?, ?, ?, ?)",
            (nonce, pubkey, action, now),
        )

    def add_treasurer(self, npub: str) -> dict:
        normalized = self._normalize_npub(npub)
        now = self._now()
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM treasurers WHERE npub = ?", (normalized,)
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO treasurers VALUES (?, 'active', ?, ?, NULL)",
                    (normalized, now, now),
                )
                self._audit(connection, "treasurer:add", 0, normalized)
                created = True
            elif existing["status"] == "active":
                created = False
            else:
                connection.execute(
                    "UPDATE treasurers SET status = 'active', updated_at = ?, "
                    "removed_at = NULL WHERE npub = ?",
                    (now, normalized),
                )
                self._audit(connection, "treasurer:add", 0, normalized)
                created = True
        result = self.get_treasurer(normalized)
        result["created"] = created
        return result

    def get_treasurer(self, npub: str) -> dict:
        normalized = self._normalize_npub(npub)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM treasurers WHERE npub = ?", (normalized,)
            ).fetchone()
        if row is None:
            raise ClearError("treasurer not found")
        return self._treasurer_response(row)

    def list_treasurers(self) -> dict:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM treasurers ORDER BY added_at, npub"
            ).fetchall()
        return {"treasurers": [self._treasurer_response(row) for row in rows]}

    def grant_treasurer(self, npub: str) -> dict:
        normalized = self._normalize_npub(npub)
        now = self._now()
        with self._transaction() as connection:
            treasurer = connection.execute(
                "SELECT * FROM treasurers WHERE npub = ?", (normalized,)
            ).fetchone()
            if treasurer is None or treasurer["status"] != "active":
                raise ClearError("treasurer must be active before grant")
            pending = connection.execute(
                "SELECT * FROM treasurer_grants "
                "WHERE npub = ? AND status = 'pending' "
                "ORDER BY created_at DESC LIMIT 1",
                (normalized,),
            ).fetchone()
            if pending is not None:
                raise ClearError("treasurer already has an unused grant")
            grant_id = str(uuid.uuid4())
            connection.execute(
                "INSERT INTO treasurer_grants VALUES "
                "(?, ?, 'keyset:create', 1, 0, 'pending', ?, ?, NULL, NULL)",
                (grant_id, normalized, now, now),
            )
            self._audit(connection, "treasurer:grant", 0, grant_id)
        return self.get_treasurer_grant(grant_id)

    def revoke_treasurer_grant(self, grant_id: str) -> dict:
        with self._transaction() as connection:
            grant = connection.execute(
                "SELECT * FROM treasurer_grants WHERE id = ?", (grant_id,)
            ).fetchone()
            if grant is None:
                raise ClearError("treasurer grant not found")
            if grant["status"] != "pending":
                raise ClearError("only pending treasurer grants can be revoked")
            connection.execute(
                "UPDATE treasurer_grants SET status = 'revoked', updated_at = ? "
                "WHERE id = ?",
                (self._now(grant["updated_at"]), grant_id),
            )
            self._audit(connection, "treasurer:grant-revoke", 0, grant_id)
        return self.get_treasurer_grant(grant_id)

    def get_treasurer_grant(self, grant_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM treasurer_grants WHERE id = ?", (grant_id,)
            ).fetchone()
        if row is None:
            raise ClearError("treasurer grant not found")
        return self._grant_response(row)

    def list_treasurer_grants(self) -> dict:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM treasurer_grants ORDER BY created_at, id"
            ).fetchall()
        return {"grants": [self._grant_response(row) for row in rows]}

    def consume_treasurer_grant(self, grant_id: str, keyset_id: str) -> dict:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM treasurer_grants WHERE id = ?", (grant_id,)
            ).fetchone()
            if row is None:
                raise ClearError("treasurer grant not found")
            if row["status"] != "pending":
                raise ClearError("treasurer grant is not pending")
            now = self._now(row["updated_at"])
            connection.execute(
                "UPDATE treasurer_grants SET uses = 1, status = 'consumed', "
                "updated_at = ?, consumed_at = ?, keyset_id = ? WHERE id = ?",
                (now, now, keyset_id, grant_id),
            )
            self._audit(connection, "treasurer:grant-consume", 0, grant_id)
        return self.get_treasurer_grant(grant_id)

    def create_cmu(
        self,
        grant_id: str,
        friendly_name: str | None = None,
        friendly_unit_alias: str | None = None,
    ) -> dict:
        keyset, secret = Keyset.random(max_order=len(self.keyset.public_keys) - 1)
        encrypted_secret = self._encrypt_keyset_secret(secret)
        now = self._now()
        with self._transaction() as connection:
            grant = self._pending_cmu_grant(connection, grant_id)
            cmu = self._create_cmu_with_connection(
                connection,
                grant,
                keyset,
                encrypted_secret,
                now,
                friendly_name=friendly_name,
                friendly_unit_alias=friendly_unit_alias,
            )
        self.keysets[keyset.id] = keyset
        self.keyset_order.append(keyset.id)
        return cmu

    def create_cmu_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="cmu:create",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        grant_id = payload.get("grant_id")
        if not isinstance(grant_id, str) or not grant_id:
            raise ClearError("treasury request grant_id is missing")
        friendly_name = payload.get("name")
        if friendly_name is not None and not isinstance(friendly_name, str):
            raise ClearError("treasury request CMU name must be a string")
        friendly_unit_alias = payload.get("unit_alias")
        if friendly_unit_alias is not None and not isinstance(
            friendly_unit_alias,
            str,
        ):
            raise ClearError("treasury request CMU unit alias must be a string")
        keyset, secret = Keyset.random(max_order=len(self.keyset.public_keys) - 1)
        encrypted_secret = self._encrypt_keyset_secret(secret)
        now = self._now()
        with self._transaction() as connection:
            self.require_treasury_enabled(connection)
            grant = self._pending_cmu_grant(connection, grant_id)
            if not self._grant_matches_pubkey(grant["npub"], event["pubkey"]):
                raise ClearError("treasury signature does not match grant treasurer")
            if connection.execute(
                "SELECT 1 FROM treasury_nonces WHERE nonce = ?",
                (payload["nonce"],),
            ).fetchone():
                raise ClearError("treasury request nonce has already been used")
            connection.execute(
                "INSERT INTO treasury_nonces VALUES (?, ?, ?, ?)",
                (payload["nonce"], event["pubkey"], payload["action"], now),
            )
            cmu = self._create_cmu_with_connection(
                connection,
                grant,
                keyset,
                encrypted_secret,
                now,
                friendly_name=friendly_name,
                friendly_unit_alias=friendly_unit_alias,
                action="cmu:create:treasury",
            )
        self.keysets[keyset.id] = keyset
        self.keyset_order.append(keyset.id)
        return cmu

    def cmu_info_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="cmu:info",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        now = self._now()
        with self._transaction() as connection:
            self._record_treasury_nonce(
                connection,
                nonce=payload["nonce"],
                pubkey=event["pubkey"],
                action=payload["action"],
                now=now,
            )
            keyset_id = payload.get("keyset_id")
            if not isinstance(keyset_id, str) or not keyset_id:
                raise ClearError("treasury request keyset_id is required")
            cmu = self._active_cmu_for_treasury_pubkey(
                connection,
                event["pubkey"],
                keyset_id,
            )
        return {
            **self._cmu_response(cmu),
            "treasurer_pubkey": event["pubkey"],
        }

    def cmu_summary_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="cmu:summary",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        now = self._now()
        with self._transaction() as connection:
            self._record_treasury_nonce(
                connection,
                nonce=payload["nonce"],
                pubkey=event["pubkey"],
                action=payload["action"],
                now=now,
            )
            keyset_id = payload.get("keyset_id")
            if not isinstance(keyset_id, str) or not keyset_id:
                raise ClearError("treasury request keyset_id is required")
            cmu = self._active_cmu_for_treasury_pubkey(
                connection,
                event["pubkey"],
                keyset_id,
            )
            summary = self._summary_for_keyset_id(connection, cmu["keyset_id"])
        return {
            **summary,
            "treasurer_pubkey": event["pubkey"],
        }

    @staticmethod
    def _validate_description(description) -> str:
        if not isinstance(description, str) or len(description) > 10000:
            raise ClearError("description must be text of at most 10000 characters")
        return description.strip()

    def update_cmu_description(self, unit_or_keyset_id: str, description: str) -> dict:
        description = self._validate_description(description)
        with self._transaction() as connection:
            cmu = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ? OR unit = ?",
                (unit_or_keyset_id, unit_or_keyset_id),
            ).fetchone()
            if cmu is None:
                raise ClearError("CMU not found")
            connection.execute(
                "UPDATE cmus SET description = ? WHERE keyset_id = ?",
                (description, cmu["keyset_id"]),
            )
            self._audit(
                connection,
                "cmu:description",
                0,
                unit_or_keyset_id,
                cmu["keyset_id"],
            )
        return self.get_cmu(unit_or_keyset_id)

    def cmu_description_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="cmu:description",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        description = self._validate_description(payload.get("description"))
        keyset_id = payload.get("keyset_id")
        if not isinstance(keyset_id, str) or not keyset_id:
            raise ClearError("treasury request keyset_id is required")
        with self._transaction() as connection:
            self._record_treasury_nonce(
                connection,
                nonce=payload["nonce"],
                pubkey=event["pubkey"],
                action=payload["action"],
                now=self._now(),
            )
            cmu = self._active_cmu_for_treasury_pubkey(
                connection,
                event["pubkey"],
                keyset_id,
            )
            connection.execute(
                "UPDATE cmus SET description = ? WHERE keyset_id = ?",
                (description, cmu["keyset_id"]),
            )
            self._audit(
                connection,
                "cmu:description:treasury",
                0,
                payload["action"],
                keyset_id,
            )
            updated = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ?",
                (keyset_id,),
            ).fetchone()
        return self._cmu_response(updated)

    def cmu_visibility_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="cmu:visibility",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        now = self._now()
        with self._transaction() as connection:
            self._record_treasury_nonce(
                connection,
                nonce=payload["nonce"],
                pubkey=event["pubkey"],
                action=payload["action"],
                now=now,
            )
            keyset_id = payload.get("keyset_id")
            if not isinstance(keyset_id, str) or not keyset_id:
                raise ClearError("treasury request keyset_id is required")
            public_listing = payload.get("public_listing")
            if not isinstance(public_listing, bool):
                raise ClearError("treasury request public_listing is required")
            cmu = self._active_cmu_for_treasury_pubkey(
                connection,
                event["pubkey"],
                keyset_id,
            )
            connection.execute(
                "UPDATE cmus SET public_listing = ? WHERE keyset_id = ?",
                (1 if public_listing else 0, cmu["keyset_id"]),
            )
            action = (
                "cmu:publish:treasury"
                if public_listing
                else "cmu:private:treasury"
            )
            self._audit(
                connection,
                action,
                0,
                payload["action"],
                cmu["keyset_id"],
            )
            updated = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ?", (cmu["keyset_id"],)
            ).fetchone()
        return {
            **self._cmu_response(updated),
            "treasurer_pubkey": event["pubkey"],
        }

    def authorize_quote_from_treasury_envelope(
        self,
        envelope: dict,
        *,
        mint_url: str,
    ) -> dict:
        try:
            payload, event = verify_envelope(
                envelope,
                expected_action="quote:authorize",
                expected_mint=mint_url,
            )
        except TreasuryAuthError as exc:
            raise ClearError(str(exc)) from exc
        quote_id = payload.get("quote_id")
        if not isinstance(quote_id, str) or not quote_id:
            raise ClearError("treasury request quote_id is missing")
        now = self._now()
        with self._transaction() as connection:
            self.require_treasury_enabled(connection)
            if connection.execute(
                "SELECT 1 FROM treasury_nonces WHERE nonce = ?",
                (payload["nonce"],),
            ).fetchone():
                raise ClearError("treasury request nonce has already been used")
            quote = connection.execute(
                "SELECT * FROM mint_quotes WHERE id = ?", (quote_id,)
            ).fetchone()
            if quote is None:
                raise ClearError("quote not found")
            cmu = connection.execute(
                """
                SELECT c.* FROM cmus c
                JOIN treasurers t ON t.npub = c.treasurer_npub
                WHERE c.keyset_id = ? AND c.status = 'active' AND t.status = 'active'
                """,
                (quote["keyset_id"],),
            ).fetchone()
            if cmu is None:
                raise ClearError("quote is not bound to an active treasurer CMU")
            if not self._grant_matches_pubkey(cmu["treasurer_npub"], event["pubkey"]):
                raise ClearError("treasury signature does not match quote CMU")
            connection.execute(
                "INSERT INTO treasury_nonces VALUES (?, ?, ?, ?)",
                (payload["nonce"], event["pubkey"], payload["action"], now),
            )
        return self.authorize_quote(quote_id)

    def _pending_cmu_grant(self, connection, grant_id: str):
        grant = connection.execute(
            "SELECT * FROM treasurer_grants WHERE id = ?", (grant_id,)
        ).fetchone()
        if grant is None:
            raise ClearError("treasurer grant not found")
        if grant["status"] != "pending":
            raise ClearError("treasurer grant is not pending")
        treasurer = connection.execute(
            "SELECT * FROM treasurers WHERE npub = ?", (grant["npub"],)
        ).fetchone()
        if treasurer is None or treasurer["status"] != "active":
            raise ClearError("treasurer must be active before CMU creation")
        return grant

    @staticmethod
    def _grant_matches_pubkey(grant_npub: str, pubkey: str) -> bool:
        if len(grant_npub) == 64:
            return grant_npub.lower() == pubkey.lower()
        try:
            return npub_to_hex(grant_npub) == pubkey.lower()
        except TreasuryAuthError:
            return False

    def _create_cmu_with_connection(
        self,
        connection,
        grant,
        keyset: Keyset,
        encrypted_secret: str,
        now: int,
        *,
        friendly_name: str | None,
        friendly_unit_alias: str | None,
        action: str = "cmu:create",
    ) -> dict:
        connection.execute(
            """
            INSERT INTO cmus(
                keyset_id, unit, fingerprint, status, friendly_name,
                friendly_unit_alias, treasurer_npub, material_kind,
                encrypted_secret, public_keys, max_order, created_at, activated_at
            )
            VALUES (?, ?, ?, 'active', ?, ?, ?, 'random-encrypted-v1', ?, ?, ?, ?, ?)
            """,
            (
                keyset.id,
                keyset.unit,
                keyset.fingerprint,
                friendly_name,
                friendly_unit_alias,
                grant["npub"],
                encrypted_secret,
                json.dumps(keyset.public_keys, sort_keys=True),
                len(keyset.public_keys) - 1,
                now,
                now,
            ),
        )
        updated_at = self._now(grant["updated_at"])
        connection.execute(
            "UPDATE treasurer_grants SET uses = 1, status = 'consumed', "
            "updated_at = ?, consumed_at = ?, keyset_id = ? WHERE id = ?",
            (updated_at, updated_at, keyset.id, grant["id"]),
        )
        self._audit(connection, action, 0, grant["id"], keyset.id)
        return self._cmu_response(
            {
                "unit": keyset.unit,
                "keyset_id": keyset.id,
                "fingerprint": keyset.fingerprint,
                "status": "active",
                "friendly_name": friendly_name,
                "friendly_unit_alias": friendly_unit_alias,
                "treasurer_npub": grant["npub"],
                "material_kind": "random-encrypted-v1",
                "public_listing": 1,
                "created_at": now,
                "activated_at": now,
            }
        )

    def get_cmu(self, unit_or_keyset_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ? OR unit = ?",
                (unit_or_keyset_id, unit_or_keyset_id),
            ).fetchone()
        if row is None:
            raise ClearError("CMU not found")
        return self._cmu_response(row)

    def update_cmu_label(
        self,
        unit_or_keyset_id: str,
        *,
        friendly_name: str | None = None,
        friendly_unit_alias: str | None = None,
    ) -> dict:
        if friendly_name is None and friendly_unit_alias is None:
            raise ClearError("at least one CMU label value must be supplied")
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ? OR unit = ?",
                (unit_or_keyset_id, unit_or_keyset_id),
            ).fetchone()
            if existing is None:
                raise ClearError("CMU not found")
            next_name = (
                friendly_name
                if friendly_name is not None
                else existing["friendly_name"]
            )
            next_unit_alias = (
                friendly_unit_alias
                if friendly_unit_alias is not None
                else existing["friendly_unit_alias"]
            )
            connection.execute(
                """
                UPDATE cmus
                SET friendly_name = ?, friendly_unit_alias = ?
                WHERE keyset_id = ?
                """,
                (next_name, next_unit_alias, existing["keyset_id"]),
            )
            self._audit(
                connection,
                "cmu:label",
                0,
                unit_or_keyset_id,
                existing["keyset_id"],
            )
        return self.get_cmu(unit_or_keyset_id)

    def set_cmu_public_listing(
        self,
        unit_or_keyset_id: str,
        *,
        public_listing: bool,
    ) -> dict:
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM cmus WHERE keyset_id = ? OR unit = ?",
                (unit_or_keyset_id, unit_or_keyset_id),
            ).fetchone()
            if existing is None:
                raise ClearError("CMU not found")
            connection.execute(
                "UPDATE cmus SET public_listing = ? WHERE keyset_id = ?",
                (1 if public_listing else 0, existing["keyset_id"]),
            )
            action = "cmu:publish" if public_listing else "cmu:private"
            self._audit(
                connection,
                action,
                0,
                unit_or_keyset_id,
                existing["keyset_id"],
            )
        return self.get_cmu(unit_or_keyset_id)

    def list_cmus(self) -> dict:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM cmus ORDER BY created_at, keyset_id"
            ).fetchall()
        return {"cmus": [self._cmu_response(row) for row in rows]}

    @staticmethod
    def _treasurer_response(row) -> dict:
        return {
            "npub": row["npub"],
            "status": row["status"],
            "added_at": row["added_at"],
            "updated_at": row["updated_at"],
            "removed_at": row["removed_at"],
        }

    @staticmethod
    def _grant_response(row) -> dict:
        return {
            "id": row["id"],
            "npub": row["npub"],
            "scope": row["scope"],
            "max_uses": row["max_uses"],
            "uses": row["uses"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "consumed_at": row["consumed_at"],
            "keyset_id": row["keyset_id"],
        }

    @staticmethod
    def _cmu_response(row) -> dict:
        return {
            "unit": row["unit"],
            "keyset_id": row["keyset_id"],
            "keyset_fingerprint": row["fingerprint"],
            "status": row["status"],
            "public_listing": bool(row["public_listing"]),
            "friendly_name": row["friendly_name"],
            "friendly_alias": row["friendly_name"],
            "description": row["description"] if "description" in row.keys() else "",
            "friendly_unit_alias": row["friendly_unit_alias"],
            "treasurer_npub": row["treasurer_npub"],
            "material_kind": row["material_kind"],
            "created_at": row["created_at"],
            "activated_at": row["activated_at"],
        }

    def _validate_outputs(self, outputs: list[BlindedMessage], keyset: Keyset) -> None:
        if any(output.id != keyset.id for output in outputs):
            raise ClearError("outputs must use this Clear currency's active keyset")
        blinded = [output.blinded_secret for output in outputs]
        if len(blinded) != len(set(blinded)):
            raise ClearError("duplicate blinded outputs are not allowed")
        for output in outputs:
            if output.amount not in keyset.private_keys:
                raise ClearError(f"unsupported denomination: {output.amount}")

    def _sign_outputs(
        self,
        connection,
        outputs,
        keyset: Keyset,
        operation: str,
    ) -> list[dict]:
        for output in outputs:
            if connection.execute(
                "SELECT 1 FROM signed_outputs WHERE b_ = ?",
                (output.blinded_secret,),
            ).fetchone():
                raise ClearError("blinded output has already been signed")
        now = self._now()
        signatures = []
        for output in outputs:
            signature = keyset.sign_blinded(output.amount, output.blinded_secret)
            connection.execute(
                "INSERT INTO signed_outputs VALUES (?, ?, ?, ?, ?, ?)",
                (
                    output.blinded_secret,
                    keyset.id,
                    output.amount,
                    signature,
                    operation,
                    now,
                ),
            )
            signatures.append(
                {"amount": output.amount, "id": keyset.id, "C_": signature}
            )
        return signatures

    def _single_input_keyset(self, inputs: list[Proof]) -> Keyset:
        keyset_ids = {proof.id for proof in inputs}
        if len(keyset_ids) != 1:
            raise ClearError("proofs from another Clear currency cannot be combined")
        keyset = self.keysets.get(next(iter(keyset_ids)))
        if keyset is None:
            raise ClearError("proofs from another Clear currency cannot be combined")
        return keyset

    def _verify_inputs(
        self,
        inputs: list[Proof],
        keyset: Keyset,
    ) -> list[tuple[Proof, str]]:
        verified: list[tuple[Proof, str]] = []
        for proof in inputs:
            try:
                y = keyset.verify_proof(
                    proof.amount, proof.secret, proof.signature
                )
            except ValueError as exc:
                raise ClearError(str(exc)) from exc
            verified.append((proof, y))
        ys = [y for _, y in verified]
        if len(ys) != len(set(ys)):
            raise ClearError("duplicate proofs are not allowed")
        return verified

    @staticmethod
    def _ensure_unspent(connection, verified: list[tuple[Proof, str]]) -> None:
        for _, y in verified:
            if connection.execute(
                "SELECT 1 FROM spent_proofs WHERE y = ?", (y,)
            ).fetchone():
                raise ClearError("proof is already spent")

    def _spend(self, connection, verified, reason: str, keyset_id: str) -> None:
        now = self._now()
        connection.executemany(
            "INSERT INTO spent_proofs VALUES (?, ?, ?, ?, ?)",
            [(y, keyset_id, proof.amount, reason, now) for proof, y in verified],
        )

    def _audit(
        self,
        connection,
        action: str,
        amount: int,
        reference: str | None,
        keyset_id: str | None = None,
    ) -> None:
        connection.execute(
            "INSERT INTO audit_log(action, keyset_id, amount, reference, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (action, keyset_id or self.keyset.id, amount, reference, self._now()),
        )
