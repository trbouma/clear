"""Cashu protocol and Clear operator models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProtocolModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class BlindedMessage(ProtocolModel):
    amount: int = Field(gt=0)
    id: str
    blinded_secret: str = Field(alias="B_")


class BlindSignature(ProtocolModel):
    amount: int
    id: str
    blind_signature: str = Field(alias="C_")


class Proof(ProtocolModel):
    amount: int = Field(gt=0)
    id: str
    secret: str = Field(min_length=1)
    signature: str = Field(alias="C")


class MintQuoteRequest(BaseModel):
    amount: int = Field(gt=0)
    unit: str
    memo: str | None = Field(default=None, max_length=280)


class MintRequest(BaseModel):
    quote: str
    outputs: list[BlindedMessage] = Field(min_length=1, max_length=128)


class SwapRequest(BaseModel):
    inputs: list[Proof] = Field(min_length=1, max_length=128)
    outputs: list[BlindedMessage] = Field(min_length=1, max_length=128)


class RestoreOutput(ProtocolModel):
    # A recovering wallet may know the blinded point before its denomination.
    amount: int = Field(ge=0, strict=True)
    id: str = Field(min_length=1, max_length=128)
    blinded_secret: str = Field(alias="B_", pattern=r"^0[23][0-9a-fA-F]{64}$")


class RestoreRequest(BaseModel):
    outputs: list[RestoreOutput] = Field(min_length=1, max_length=256)


class CheckStateRequest(BaseModel):
    Ys: list[str] = Field(min_length=1, max_length=256)


class RetireRequest(BaseModel):
    inputs: list[Proof] = Field(min_length=1, max_length=128)
    memo: str | None = Field(default=None, max_length=280)


class RootSendRequest(BaseModel):
    amount: int = Field(gt=0)
    address: str = Field(min_length=1, max_length=256)
    memo: str | None = Field(default=None, max_length=200)
    relays: list[str] = Field(default_factory=list, max_length=8)
    allow_internal_mint_delivery: bool = False
    expiration: int | None = None


class TreasurerRequest(BaseModel):
    npub: str = Field(min_length=1, max_length=256)


class TreasurerGrantRequest(BaseModel):
    npub: str = Field(min_length=1, max_length=256)


class CMUCreateRequest(BaseModel):
    grant_id: str = Field(min_length=1, max_length=128)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    unit_alias: str | None = Field(default=None, min_length=1, max_length=40)


class CMULabelRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    unit_alias: str | None = Field(default=None, min_length=1, max_length=40)


class CMUDescriptionRequest(BaseModel):
    description: str = Field(max_length=10000)


class CMUVisibilityRequest(BaseModel):
    public_listing: bool


class TreasuryEnvelopeRequest(BaseModel):
    payload: dict = Field()
    event: dict = Field()


class TreasuryDisableRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=280)


class ServiceCommissioningRequest(BaseModel):
    operator_npub: str = Field(min_length=1, max_length=256)


class ServiceAttestationRequest(BaseModel):
    event: dict = Field()
