"""Command-line entry point for Clear."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

import uvicorn

from clear.config import Settings
from clear.main import create_app


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        prog="clear",
        description=("Run Clear - Credit-Liability Ecash: Authorized and Redeemable."),
    )
    result.add_argument("--host", default="127.0.0.1")
    result.add_argument("--port", type=int, default=3339)
    result.add_argument("--database", type=Path)
    result.add_argument("--currency-name")
    result.add_argument("--mint-url")
    result.add_argument(
        "--surface",
        choices=("all", "public", "operator"),
        default="all",
        help="API surface to serve.",
    )
    result.add_argument("--log-level", default="info")
    commands = result.add_subparsers(dest="command")
    convert = commands.add_parser("token-convert", help="Convert one V4 token offline")
    convert.add_argument("--to", choices=("bech32m", "cashuB"), required=True)
    return result


def main() -> None:
    cli = parser()
    args = cli.parse_args()
    if args.command == "token-convert":
        from getpass import getpass

        from clear.token_sharing import MAX_SHARED
        from clear.tokens import bech32m_to_cashub, cashub_to_bech32m

        convert = cashub_to_bech32m if args.to == "bech32m" else bech32m_to_cashub
        token = (
            getpass("Private token: ")
            if sys.stdin.isatty()
            else sys.stdin.read(MAX_SHARED + 16)
        )
        try:
            if len(token) >= MAX_SHARED + 16:
                raise ValueError
            result = convert(token)
        except ValueError:
            cli.error("Invalid token or unsupported keyset")
        print(result)
        return
    settings = Settings.from_env()
    overrides = {}
    if args.database is not None:
        if settings.postgres_url is not None:
            raise ValueError("--database is only valid with SQLite")
        overrides["database_path"] = args.database
    if args.currency_name is not None:
        overrides["currency_name"] = args.currency_name
    if args.mint_url is not None:
        overrides["mint_url"] = args.mint_url.rstrip("/")
    elif "CLEAR_MINT_URL" not in os.environ:
        overrides["mint_url"] = f"http://{args.host}:{args.port}"
    configured = replace(settings, **overrides)
    uvicorn.run(
        create_app(configured, surface=args.surface),
        host=args.host,
        port=args.port,
        log_level=args.log_level,
    )
