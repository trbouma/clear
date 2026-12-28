"""Acorn-compatible sharing envelope. Proof validation stays in clear.tokens."""

import base64
import re

import bech32

HRP = "cashub"
PREFIX = HRP + "1"
MAX_STANDARD = 128 * 1024  # Acorn's V4 limit, not Clear's general token limit.
MAX_SHARED = len(PREFIX) + 1 + ((MAX_STANDARD - 6) * 6 + 4) // 5 + 6
BECH32M = 0x2BC830A3


def is_shared(value: str) -> bool:
    return value.startswith((PREFIX, PREFIX.upper()))


def _polymod(words: list[int]) -> int:
    return bech32.bech32_polymod(bech32.bech32_hrp_expand(HRP) + words)


def wrap(value: str) -> str:
    """Encode unchanged V4 CBOR with a word for the original padding count."""
    if len(value) > MAX_STANDARD or not re.fullmatch(
        r"cashuB[A-Za-z0-9_-]+={0,2}", value
    ):
        raise ValueError("Invalid or oversized cashuB token")
    encoded = value[6:]
    bare = encoded.rstrip("=")
    raw = base64.urlsafe_b64decode(bare + "=" * (-len(bare) % 4))
    canonical = base64.urlsafe_b64encode(raw).decode("ascii")
    if encoded not in (canonical, canonical.rstrip("=")):
        raise ValueError("Invalid cashuB padding")
    words = [len(encoded) - len(bare)] + bech32.convertbits(raw, 8, 5)
    check = _polymod(words + [0] * 6) ^ BECH32M
    words.extend((check >> shift) & 31 for shift in range(25, -1, -5))
    return PREFIX + "".join(bech32.CHARSET[word] for word in words)


def unwrap(value: str) -> str:
    """Check the envelope and restore exact request bytes before receipt lookup."""
    if (
        not 14 < len(value) <= MAX_SHARED
        or not value.isascii()
        or not is_shared(value)
        or (value != value.lower() and value != value.upper())
    ):
        raise ValueError("Invalid Bech32m token")
    try:
        words = [bech32.CHARSET.index(c) for c in value[len(PREFIX) :].lower()]
    except ValueError:
        raise ValueError("Invalid Bech32m alphabet") from None
    if words[0] > 2 or _polymod(words) != BECH32M:
        raise ValueError("Invalid Bech32m checksum or padding count")
    raw = bech32.convertbits(words[1:-6], 5, 8, pad=False)
    if not raw or words[0] not in (0, -len(raw) % 3):
        raise ValueError("Invalid Bech32m token padding")
    encoded = base64.urlsafe_b64encode(bytes(raw)).decode("ascii").rstrip("=")
    token = "cashuB" + encoded + "=" * words[0]
    if len(token) > MAX_STANDARD:
        raise ValueError("Token exceeds sharing limit")
    return token
