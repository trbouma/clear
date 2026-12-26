"""Runtime configuration for Clear."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from ipaddress import ip_network
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from stroma import KeyError as StromaKeyError
from stroma import Keys, fips_ipv6_address

SERVICE_MANAGEMENT_MODES = {"independent", "mainstay-managed"}
DEFAULT_ROOT_API_ALLOWED_NETWORKS = (
    "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"
)


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path | None
    master_secret: str
    operator_token: str
    currency_name: str = "Clear Mint Units"
    mint_title: str = "Clear Mint"
    mint_tag_line: str = "Privately issued community value."
    mint_url: str = "http://127.0.0.1:3339"
    max_order: int = 20
    root_authority_npub: str | None = None
    currency_alias: str | None = None
    currency_unit_alias: str | None = None
    key_encryption_key: str | None = None
    root_api_loopback_only: bool = True
    root_api_allowed_networks: str = DEFAULT_ROOT_API_ALLOWED_NETWORKS
    mint_service_nsec: str | None = None
    mint_service_management: str = "independent"

    postgres_url: str | None = field(default=None, repr=False)

    token_refresh: str = "off"
    token_split: str = "off"
    token_consolidate: str = "off"

    payment_requests: str = "off"
    payment_relay: str = ""
    payment_nsec: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if self.payment_requests not in {"off", "on", "drain"}:
            raise ValueError("CLEAR_PAYMENT_REQUESTS must be off, on or drain")
        if self.payment_requests != "off":
            relay = urlsplit(self.payment_relay)
            if (
                relay.scheme != "wss"
                or not relay.hostname
                or relay.username is not None
                or relay.query
                or relay.fragment
                or len(self.payment_relay) > 240
            ):
                raise ValueError("configure CLEAR_PAYMENT_RELAY with a wss URL")
            if not self.payment_nsec.startswith("nsec1"):
                raise ValueError("configure CLEAR_PAYMENT_NSEC")
            try:
                receiver = Keys(priv_k=self.payment_nsec).public_key_bech32()
            except StromaKeyError as exc:
                raise ValueError("invalid CLEAR_PAYMENT_NSEC") from exc
            if receiver in {self.mint_service_npub, self.root_authority_npub}:
                raise ValueError("use a dedicated payment inbox key")
        if self.token_consolidate not in {"off", "on", "drain"}:
            raise ValueError("CLEAR_TOKEN_CONSOLIDATE must be off, on or drain")
        if self.token_split not in {"off", "on", "drain"}:
            raise ValueError("CLEAR_TOKEN_SPLIT must be off, on or drain")
        if self.token_refresh not in {"off", "on", "drain"}:
            raise ValueError("CLEAR_TOKEN_REFRESH must be off, on or drain")
        if (self.database_path is None) == (self.postgres_url is None):
            raise ValueError("choose exactly one Clear database")
        if self.database_path and str(self.database_path).lower().startswith(
            ("postgres:", "postgresql:")
        ):
            raise ValueError("use CLEAR_POSTGRES_URL for PostgreSQL")
        if self.postgres_url is not None:
            from clear.postgres import validate_url

            validate_url(self.postgres_url)
        if len(self.master_secret) < 32:
            raise ValueError("master_secret must contain at least 32 characters")
        if len(self.operator_token) < 24:
            raise ValueError("operator_token must contain at least 24 characters")
        if not 1 <= self.max_order <= 30:
            raise ValueError("max_order must be between 1 and 30")
        if self.mint_service_management not in SERVICE_MANAGEMENT_MODES:
            raise ValueError("unsupported mint service management mode")
        if self.mint_service_management == "mainstay-managed" and not (
            self.mint_service_nsec
        ):
            raise ValueError("mainstay-managed Clear requires CLEAR_MINT_SERVICE_NSEC")
        for network in self.root_api_allowed_networks.split(","):
            if network.strip():
                ip_network(network.strip())
        if self.mint_service_nsec:
            try:
                Keys(priv_k=self.mint_service_nsec)
            except StromaKeyError as exc:
                raise ValueError("CLEAR_MINT_SERVICE_NSEC is invalid") from exc

    @property
    def mint_service_npub(self) -> str | None:
        if not self.mint_service_nsec:
            return None
        return Keys(priv_k=self.mint_service_nsec).public_key_bech32()

    @property
    def mint_service_fips_ipv6_address(self) -> str | None:
        if not self.mint_service_npub:
            return None
        return fips_ipv6_address(self.mint_service_npub)

    @classmethod
    def from_env(cls) -> Settings:
        env_file = Path.cwd() / ".env"
        if env_file.is_file():
            load_dotenv(env_file, override=False)

        master_secret = os.getenv("CLEAR_MASTER_SECRET", "")
        operator_token = os.getenv("CLEAR_OPERATOR_TOKEN", "")
        if not master_secret or not operator_token:
            raise RuntimeError(
                "CLEAR_MASTER_SECRET and CLEAR_OPERATOR_TOKEN must be configured"
            )
        backend = os.getenv("CLEAR_STORAGE", "sqlite")
        url = os.getenv("CLEAR_POSTGRES_URL") or None
        path = os.getenv("CLEAR_DATABASE")
        if backend == "postgresql":
            if path or not url:
                raise ValueError("PostgreSQL requires CLEAR_POSTGRES_URL only")
        elif backend != "sqlite" or url:
            raise ValueError("invalid or conflicting CLEAR_STORAGE settings")
        return cls(
            database_path=(
                None if url else Path(path or "./data/clear.sqlite3").expanduser()
            ),
            postgres_url=url,
            payment_requests=os.getenv("CLEAR_PAYMENT_REQUESTS", "off"),
            payment_relay=os.getenv("CLEAR_PAYMENT_RELAY", ""),
            payment_nsec=os.getenv("CLEAR_PAYMENT_NSEC", ""),
            token_consolidate=os.getenv("CLEAR_TOKEN_CONSOLIDATE", "off"),
            token_split=os.getenv("CLEAR_TOKEN_SPLIT", "off"),
            token_refresh=os.getenv("CLEAR_TOKEN_REFRESH", "off"),
            master_secret=master_secret,
            operator_token=operator_token,
            currency_name=os.getenv("CLEAR_CURRENCY_NAME", "Clear Mint Units"),
            mint_title=os.getenv("CLEAR_MINT_TITLE", "Clear Mint"),
            mint_tag_line=os.getenv(
                "CLEAR_MINT_TAG_LINE",
                "Privately issued community value.",
            ),
            mint_url=os.getenv("CLEAR_MINT_URL", "http://127.0.0.1:3339").rstrip("/"),
            max_order=int(os.getenv("CLEAR_MAX_ORDER", "20")),
            root_authority_npub=os.getenv("CLEAR_ROOT_AUTHORITY_NPUB") or None,
            currency_alias=os.getenv("CLEAR_CURRENCY_ALIAS") or None,
            currency_unit_alias=os.getenv("CLEAR_CURRENCY_UNIT_ALIAS") or None,
            key_encryption_key=os.getenv("CLEAR_KEY_ENCRYPTION_KEY") or None,
            root_api_loopback_only=(
                os.getenv("CLEAR_ROOT_API_LOOPBACK_ONLY", "true").lower()
                not in {"0", "false", "no", "off"}
            ),
            root_api_allowed_networks=os.getenv(
                "CLEAR_ROOT_API_ALLOWED_NETWORKS",
                DEFAULT_ROOT_API_ALLOWED_NETWORKS,
            ),
            mint_service_nsec=os.getenv("CLEAR_MINT_SERVICE_NSEC") or None,
            mint_service_management=os.getenv(
                "CLEAR_MINT_SERVICE_MANAGEMENT", "independent"
            ),
        )
