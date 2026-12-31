"""The only changes the application can make, each with the same contract. Anything else is refused."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class ActionRefused(Exception):
    """The other system said no: nothing was written. `code` is safe to log."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Document:
    """A change as the other system holds it."""

    ref: str
    kind: str
    place: str
    sku: str
    quantity: int


class BusinessSystem(Protocol):
    url: str

    def available(self, kind: str, place: str, sku: str) -> int: ...

    def find(self, key: str) -> Document | None: ...

    def write(self, key: str, kind: str, place: str, sku: str, quantity: int) -> Document:
        """Any exception but ActionRefused leaves the outcome unknown."""


class ReserveInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    site: str = Field(min_length=1, max_length=64)
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=100_000)

    @property
    def place(self) -> str:
        return self.site


class OrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    supplier: str = Field(min_length=1, max_length=64)
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=100_000)

    @property
    def place(self) -> str:
        return self.supplier


@dataclass(frozen=True)
class Tool:
    key: str
    version: int
    kind: str
    input_model: type[ReserveInput] | type[OrderInput]
    system: BusinessSystem
    check_write: Callable[[str], None]

    def dry_run(self, args: dict) -> bool:
        """Would it be accepted now? Reads only."""
        x = self.input_model.model_validate(args)
        return x.quantity <= self.system.available(self.kind, x.place, x.sku)

    def execute(self, key: str, args: dict) -> Document:
        x = self.input_model.model_validate(args)
        self.check_write(self.system.url)
        return self.system.write(key, self.kind, x.place, x.sku, x.quantity)

    def verify(self, key: str, args: dict) -> Document | None:
        """Read back. None if absent; refused if it is not what was asked."""
        x = self.input_model.model_validate(args)
        doc = self.system.find(key)
        if doc and (doc.kind, doc.place, doc.sku, doc.quantity) != (self.kind, x.place, x.sku, x.quantity):
            raise ActionRefused("mismatch")
        return doc


def build_registry(system: BusinessSystem, check_write: Callable[[str], None]) -> dict[str, Tool]:
    tools = (
        Tool("stock.reserve", 1, "reservation", ReserveInput, system, check_write),
        Tool("purchase.create_test_order", 1, "test_order", OrderInput, system, check_write),
    )
    return {t.key: t for t in tools}
