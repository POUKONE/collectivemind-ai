"""Count what a mission cost its callers, and compare the same mission with and without a learned procedure.

    python -m collectivemind.workflows.measure                  # simulated comparison, in a temporary database
    python -m collectivemind.workflows.measure --mission ID     # one mission of the configured database

The simulation counts exchanges with a perfect agent and callers who answer at once: the fewest possible, on both
sides. It says nothing about time, and nothing about real calls.
"""

import argparse
import json
import tempfile
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from collectivemind.config import LabMode, Settings
from collectivemind.llm.base import Turn
from collectivemind.missions.desk import MissionDesk
from collectivemind.missions.engine import OVER
from collectivemind.storage.models import ActionRow, Base, Event, Mission, Participant, WorkflowRun
from collectivemind.storage.store import Store


@dataclass(frozen=True)
class Measure:
    status: str
    calls: int
    turns: int  # times a caller spoke, until the result was known
    tools: int
    refused: int  # tools that were refused or failed
    documents: list[tuple[str, int]]  # step, quantity: only what was read back
    procedure: str  # how a learned procedure served, or why not


def measure(db: Engine, mission_id: str) -> Measure:
    """Up to the result. What is said afterwards, such as publishing a procedure, is not part of the mission."""
    with Session(db) as s:
        m = s.get(Mission, mission_id)
        if m is None:
            raise ValueError("unknown mission")
        calls = list(s.scalars(select(Participant.call_sid).where(Participant.mission_id == mission_id)))
        moves = select(Event).where(Event.mission_id == mission_id, Event.type == "mission_status").order_by(Event.id)
        end = next((e.id for e in s.scalars(moves) if e.data["to"] in OVER), None)
        events = select(Event).where(Event.call_sid.in_(calls), Event.type.in_(("heard", "tool"))).order_by(Event.id)
        counted = []
        for e in s.scalars(events):
            if end and e.id > end and e.type == "heard":
                break  # the tool that gave the result is recorded just after it, and still counts
            counted.append(e)
        tools = [e for e in counted if e.type == "tool"]
        done = select(ActionRow).where(ActionRow.mission_id == mission_id, ActionRow.status == "VERIFIED")
        run = s.get(WorkflowRun, mission_id)
        return Measure(
            m.status, len({e.call_sid for e in counted}), len(counted) - len(tools), len(tools),
            sum(not e.data["ok"] for e in tools),
            [(a.step_id, a.input["quantity"]) for a in s.scalars(done.order_by(ActionRow.started_at))],
            "none" if run is None else f"{run.mode} {run.reason or ''}".strip(),
        )


class Phone:
    """A caller and a perfect agent: each time the caller speaks, the right tool is used."""

    def __init__(self, missions, store: Store, sid: str):
        store.admit(sid)
        self.store, self.sid, self.desk = store, sid, MissionDesk(missions, sid)

    def says(self, tool: str, **args) -> dict:
        self.desk.turn += 1
        self.store.save_turn(self.sid, self.desk.turn, Turn("user", "(simulated)"))
        result = self.desk._call(tool, args)
        if not result.ok:
            raise RuntimeError(f"{tool}: {result.text}")
        return json.loads(result.text)

    def types_code(self) -> None:
        self.desk.turn += 1
        self.store.save_turn(self.sid, self.desk.turn, Turn("user", "(simulated)"))
        self.desk.type_code(self.desk.engine.identity.pin)

    def may(self, tool: str) -> bool:
        return tool in self.desk._look()[1]


def live(missions, store: Store, name: str, request: dict, miscounts: int | None = None, publish: bool = False) -> str:
    """One mission, by whichever path the application asks for. Returns its id."""
    boss = Phone(missions, store, f"{name}-1")
    boss.says("update_request", **request)
    state = boss.says("confirm_request")
    mission = missions.link(boss.sid).mission_id
    if boss.may("decide_plan"):
        boss.says("decide_plan", approved=True)
    elif "codes" in state and state["status"] == "COLLECTING":
        manager = Phone(missions, store, f"{name}-2")
        manager.says("join_mission", code=state["codes"][missions.pack.approver])
        manager.types_code()
        state = manager.says("record_consent", agreed=True)
        asked = next(x for x in state["reportable"] if all(p in state["open_questions"][0] for p in x.split("/")[1:]))
        truth = next(c.value for c in missions.source.read(request) if c.subject == asked)
        first = truth if miscounts is None else miscounts
        state = manager.says("report_fact", subject=asked, value=first, unit=request["unit"])
        if first != truth:
            manager.says("settle_conflict", subject=asked, value=truth, evidence="counted again")
        manager.says("decide_plan", approved=True)
        if publish:
            manager.says("reuse_experience", agreed=True)
            manager.says("publish_procedure", approved=True)
    return mission


A1 = {"sku": "SKU-CIM-01", "quantity": 200, "unit": "bag", "site": "LAB-A", "deadline_hours": 24}
A2 = A1 | {"sku": "SKU-CIM-02", "quantity": 160}
SECOND = {
    "another item (A2)": A2,
    "smaller quantity": A2 | {"quantity": 90},
    "same item again": A1 | {"quantity": 150},
    "stock runs short": A2 | {"quantity": 180},
    "above the limit": A2 | {"quantity": 201},
    "delivery too late": A2 | {"deadline_hours": 12},
    "another destination": A2 | {"site": "LAB-B", "quantity": 90},
}


def compare(fixture: Path, request: dict, learned: bool) -> tuple[Measure, Measure]:
    """A first mission, then the request, on full stock. The only difference is whether the procedure was published."""
    from collectivemind.api.app import build_missions

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        url = f"sqlite:///{Path(folder, 'compare.db').as_posix()}"
        settings = Settings(
            _env_file=None, database_url=url, stock_fixture=fixture, lab_mode=LabMode.LAB_WRITE,
            write_host_allowlist="lab-ledger", caller_check="pin", manager_pin=f"135{secrets.randbelow(1000):03d}",
        )
        store = Store(url, 100, 1000, 60)
        try:
            Base.metadata.create_all(store.engine)
            missions = build_missions(settings, store)
            first = live(missions, store, "first", A1, miscounts=80, publish=learned)
            missions.source.reset()
            second = live(missions, store, "second", request)
            return measure(store.engine, first), measure(store.engine, second)
        finally:
            store.engine.dispose()


def table(fixture: Path, say: Callable[[str], None] = print) -> None:
    say("SIMULATED: perfect agent, immediate answers, fictional stock. Exchanges only, no time, no real call.")
    first = compare(fixture, A2, True)[0]
    say(f"first mission: {first.calls} calls, {first.turns} turns, {first.tools} tools, {first.status}")
    say(f"{'second mission':<22}{'calls':>9}{'turns':>9}{'tools':>9}  same documents  path")
    for i, (name, request) in enumerate(SECOND.items()):
        both = {learned: compare(fixture, request, learned)[1] for learned in ((False, True) if i % 2 else (True, False))}
        a, b = both[False], both[True]
        numbers = "".join(f"{f'{x} -> {y}':>9}" for x, y in ((a.calls, b.calls), (a.turns, b.turns), (a.tools, b.tools)))
        same = "yes" if (a.status, a.documents) == (b.status, b.documents) else "NO"
        say(f"{name:<22}{numbers}  {same:<14}  {b.procedure}, {b.status}")


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m collectivemind.workflows.measure", description="Exchanges per mission.")
    p.add_argument("--mission", metavar="ID")
    a = p.parse_args(argv)
    settings = settings or Settings()
    if not a.mission:
        table(Settings.model_fields["stock_fixture"].default)
        return 0
    url = settings.database_url.get_secret_value()
    if not url:
        print("DATABASE_URL is missing.")
        return 2
    engine = create_engine(url)
    try:
        print(measure(engine, a.mission))
        return 0
    except ValueError as e:
        print(e)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
