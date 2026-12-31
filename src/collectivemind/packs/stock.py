"""Stock replenishment: the only place that knows about SKUs, sites and suppliers."""

import json
import re
from pathlib import Path
from typing import get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from collectivemind.missions.model import Claim, Conflict, Knowledge, MissionError
from collectivemind.workflows.dsl import ToolUse, Workflow

UNITS = {"bag": "bag", "bags": "bag", "sac": "bag", "sacs": "bag"}
SOLD_BY = {"SKU-CIM-01": "bag", "SKU-CIM-02": "bag"}
SITES = ("LAB-A", "LAB-B")
SUPPLIER = "LAB-F01"


def count(n: int, unit: str) -> str:
    return f"{n} {unit}" + ("s" if n > 1 else "")


def spoken(site: str) -> str:
    return site.replace("-", " ").title()


class StockContract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sku: str | None = Field(
        default=None, min_length=1, max_length=64, description="A catalog key. No match: do not save the request."
    )
    quantity: int | None = Field(default=None, gt=0, le=100_000, strict=True)
    unit: str | None = Field(default=None, description="bag. Never the name of an item.")
    site: str | None = Field(default=None, description=" or ".join(SITES))
    deadline_hours: int | None = Field(default=None, gt=0, le=8760, strict=True)

    @field_validator("sku")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v

    @field_validator("site")
    @classmethod
    def _known_site(cls, v: str | None) -> str | None:
        if v is None:
            return v
        site = re.sub(r"[\s-]+", "-", v.upper())  # callers say "Lab A"
        if site not in SITES:
            raise ValueError(f"unknown site, expected one of {SITES}")
        return site

    @field_validator("unit")
    @classmethod
    def _known_unit(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v.lower() not in UNITS:
            raise ValueError("unknown unit, expected bag")
        return UNITS[v.lower()]

    @model_validator(mode="after")
    def _only_unit(self) -> "StockContract":
        """An item sold in one unit needs no question. The caller still hears it restated before confirming."""
        if self.unit is None and self.sku in SOLD_BY:
            self.unit = SOLD_BY[self.sku]
        return self


class StockPack:
    domain = "stock"
    roles = ("stock manager",)  # who can be invited, besides the requester
    approver = "stock manager"
    catalog = {"SKU-CIM-01": "bag of cement", "SKU-CIM-02": "bag of white cement"}
    contract_model = StockContract
    workflow_tools = {
        "stock.reserve": ToolUse(place="site", limit="stock"),
        "purchase.create_test_order": ToolUse(place="supplier", limit="supplier", delay="lead_time"),
    }
    first_sources = ("stock",)  # ordering while some stock is ignored would be a mistake
    questions = {
        "sku": "Which item do you need?",
        "quantity": "How many do you need?",
        "unit": "In which unit?",
        "site": "Which site should receive it?",
        "deadline_hours": "In how many hours do you need it?",
    }

    @staticmethod
    def stock(site: str, sku: str) -> str:
        return f"stock/{site}/{sku}"

    @staticmethod
    def supply(sku: str) -> str:
        return f"supplier/{SUPPLIER}/{sku}"

    @staticmethod
    def lead_time(sku: str) -> str:
        return f"lead_time/{SUPPLIER}/{sku}"

    def required(self, contract: dict) -> dict[str, str]:
        """Every fact the plan needs, with its unit."""
        sku, unit = contract["sku"], contract["unit"]
        return {
            **{self.stock(site, sku): unit for site in SITES},
            self.supply(sku): unit,
            self.lead_time(sku): "hour",
        }

    @staticmethod
    def workflow_variables() -> dict[str, str]:
        fields = StockContract.model_fields.items()
        return {n: "positive_integer" if int in get_args(f.annotation) else "text" for n, f in fields}

    def fact_names(self) -> set[str]:
        """The same facts, whatever the item: "stock.LAB-A"."""
        return {".".join(x.split("/")[:2]) for x in self.required({"sku": "", "unit": ""})}

    @staticmethod
    def may_report(role: str, subject: str) -> bool:
        return role == "stock manager" and subject.startswith("stock/")

    @staticmethod
    def normal_unit(unit: str) -> str:
        return UNITS.get(unit.strip().lower(), unit)

    def missing_fact(self, subject: str) -> str:
        kind, place, sku = subject.split("/", 2)
        what = {"stock": f"the stock of {sku} at {place}", "supplier": f"what {place} can supply of {sku}"}
        return f"I still need {what.get(kind, f'the delivery time of {place} for {sku}')}."

    def human_check(self, contract: dict, known: Knowledge) -> str:
        site = max(SITES, key=lambda s: known.facts[self.stock(s, contract["sku"])])
        return self.ask_check(self.stock(site, contract["sku"]))

    @staticmethod
    def ask_check(subject: str) -> str:
        _, place, sku = subject.split("/", 2)
        return f"Can the stock manager confirm the stock of {sku} at {place}?"

    def conflict_question(self, conflict: Conflict) -> str:
        kind, place, sku = conflict.subject.split("/", 2)
        said = " and ".join(f"{c.source} says {c.value}" for c in conflict.claims)
        about = {"stock": "stock", "supplier": "supply"}.get(kind, "delivery time")
        return f"The sources disagree on the {about} of {sku} at {place}: {said}. Can someone check?"

    def plan(self, contract: dict, facts: dict[str, int]) -> dict:
        """Recomputed from current facts every time. Steps with nothing to do are left out."""
        sku, need = contract["sku"], contract["quantity"]
        left, steps = need, []
        for site in sorted(SITES, key=lambda s: s != contract["site"]):  # what is already on site first
            if quantity := min(left, facts[self.stock(site, sku)]):
                steps.append(self._step(f"reserve_{site}", "stock.reserve", [], site=site, sku=sku, quantity=quantity))
                left -= quantity
        on_time = facts[self.lead_time(sku)] <= contract["deadline_hours"]
        if on_time and (quantity := min(left, facts[self.supply(sku)])):
            steps.append(
                self._step(
                    "order", "purchase.create_test_order", [s["id"] for s in steps],
                    supplier=SUPPLIER, sku=sku, quantity=quantity,
                )
            )
            left -= quantity
        if steps:
            steps.append(self._step("verify", "action.verify", [s["id"] for s in steps], approval=False))
        return {"steps": steps, "requested": need, "shortfall": left, "supplier_on_time": on_time}

    @staticmethod
    def say_result(contract: dict, plan: dict, actions: dict[str, str]) -> str:
        """What was really done, step by step. Only what was read back counts."""
        unit, missing, said = contract["unit"], contract["quantity"], []
        for step in plan["steps"]:
            what = step["input"]
            if step["tool_key"] == "stock.reserve":
                name = f"the reservation of {count(what['quantity'], unit)} at {spoken(what['site'])}"
            elif step["tool_key"] == "purchase.create_test_order":
                name = f"the test order of {count(what['quantity'], unit)} from the supplier"
            else:
                continue
            match actions.get(step["id"]):
                case "VERIFIED":
                    missing -= what["quantity"]
                    said.append(f"{name} is recorded and checked.")
                case "FAILED":
                    said.append(f"{name} failed.")
                case None:
                    said.append(f"{name} was not attempted.")
                case _:
                    said.append(f"{name} could not be confirmed: someone must check before asking again.")
        if missing:
            said.append(f"{count(missing, unit)} still missing.")
        return " ".join(["In the test system:", *(x[0].upper() + x[1:] for x in said)])

    @staticmethod
    def say_plan(contract: dict, plan: dict) -> str:
        """The whole plan in spoken words, so that the model has no step or shortfall to forget."""
        unit = contract["unit"]
        parts = []
        for step in plan["steps"]:
            what = step["input"]
            if step["tool_key"] == "stock.reserve":
                parts.append(f"reserve {count(what['quantity'], unit)} at {spoken(what['site'])}")
            elif step["tool_key"] == "purchase.create_test_order":
                parts.append(f"order {count(what['quantity'], unit)} from the supplier")
        said = [f"The plan is to {' and '.join(parts)}." if parts else "No stock can be proposed."]
        if left := plan["shortfall"]:
            late = "" if plan["supplier_on_time"] else ", and the supplier cannot deliver in time"
            said.append(f"{count(left, unit)} would still be missing{late}.")
        return " ".join([*said, "Nothing is reserved yet."])

    @staticmethod
    def say_workflow(w: Workflow) -> str:
        """Everything the approver commits to, in spoken words: scope, steps, who decides next time, limits."""
        scope = []
        for c in w.conditions:
            if c.left == "$site":
                scope.insert(0, f"for {spoken(c.right)}")
            elif c.left == "$quantity":
                scope.append(f"when {spoken(c.right.split('.')[2])} has enough")
            else:
                scope.append(f"when {spoken(c.left.split('.')[2])} is empty")
        steps = []
        for s in w.steps[1:-1]:
            if s.tool_key == "stock.reserve":
                steps.append(f"reserve at {spoken(s.input_map['site'])}")
            else:
                steps.append("order the rest from the supplier" if steps else "order from the supplier")
        if w.human_checks:
            places = " and ".join(spoken(x.split(".")[2]) for x in w.human_checks)
            who = f"You would still confirm the stock at {places} and approve each time"
        else:
            who = "Requesters could then approve it themselves, without you"
        x = w.limits
        return (
            f"The procedure, for any item, {' and '.join(scope)}: {', then '.join(steps)}. "
            f"{who}, up to {x.max_quantity} units, {x.max_runs_per_day} times a day, for {x.valid_days} days."
        )

    @staticmethod
    def _step(id: str, tool_key: str, deps: list[str], approval: bool = True, **input) -> dict:
        return {"id": id, "tool_key": tool_key, "deps": deps, "requires_approval": approval, "input": input}


class FixtureStock:
    """`stock.read` over a synthetic snapshot. A lab mock, not an ERP integration."""

    def __init__(self, path: Path):
        self.path = path

    def item(self, sku: str) -> dict | None:
        """Several items under `items`, or the only one of the request."""
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if "items" in data:
            return data["items"].get(sku)
        return data | {"unit": data["request"]["unit"]} if data["request"]["sku"] == sku else None

    def read(self, contract: dict) -> list[Claim]:
        sku = contract["sku"]
        if (data := self.item(sku)) is None:
            return []
        unit = UNITS[data["unit"]]
        supplier = data["supplier"]
        if supplier["id"] != SUPPLIER:
            raise MissionError("unexpected supplier in fixture")
        return [
            *(Claim(StockPack.stock(s, sku), n, unit, "stock system") for s, n in data["stock"].items()),
            Claim(StockPack.supply(sku), supplier["available"], unit, "supplier system"),
            Claim(StockPack.lead_time(sku), supplier["lead_time_hours"], "hour", "supplier system"),
        ]
