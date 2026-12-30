import json
from pathlib import Path

import pytest

LAB = Path(__file__).parent.parent / "lab"


@pytest.mark.parametrize("path", sorted((LAB / "fixtures").glob("stock_*.json")), ids=lambda p: p.stem)
def test_expected_state_is_consistent(path):
    fx = json.loads(path.read_text(encoding="utf-8"))
    need, exp = fx["request"]["quantity"], fx["expected_state"]
    assert fx["synthetic"] is True
    assert exp["reserved"] == min(need, fx["stock"]["LAB-B"])
    assert exp["ordered"] == min(need - exp["reserved"], fx["supplier"]["available"])
    assert exp["shortfall"] == need - exp["reserved"] - exp["ordered"]
    assert (exp["mission_status"] == "COMPLETED") == (exp["shortfall"] == 0)


def test_all_lab_scenarios_are_listed():
    ids = [s["id"] for s in json.loads((LAB / "scenarios/index.json").read_text(encoding="utf-8"))]
    assert ids == [f"L{n:02}" for n in range(1, 13)]
