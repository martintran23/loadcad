import json
from pathlib import Path

import pytest

from loadcad.materials.cards import get_card
from loadcad.search import (
    compare_winners,
    completed_iteration,
    is_feasible,
    require_target,
    select_smallest,
)

STUDIES = Path(__file__).resolve().parents[1] / "studies"


def _solved(thickness: float, fillet: float, volume: float, stress: float) -> dict:
    record = completed_iteration(
        {
            "max_nodal_von_mises_mpa": stress,
            "thickness_mm": thickness,
            "fillet_radius_mm": fillet,
            "volume_mm3": volume,
            "element_size_mm": 5.0,
            "node_count": 10,
            "element_count": 4,
            "min_sicn": 0.2,
            "max_displacement_mm": 0.1,
        },
        get_card("aluminum_6061_t6"),
    )
    return record


def test_target_must_be_positive():
    with pytest.raises(ValueError):
        require_target(0.0)
    with pytest.raises(ValueError):
        require_target(float("nan"))


def test_smallest_feasible_volume_wins():
    iterations = [
        _solved(4.0, 2.0, 12000.0, 80.0),
        _solved(5.0, 3.0, 17000.0, 30.0),
        _solved(8.0, 4.0, 24000.0, 20.0),
    ]
    selection = select_smallest(iterations, 2.0)
    assert selection["target_met"] is True
    assert selection["feasible_count"] == 3
    assert selection["winner"]["thickness_mm"] == 4.0
    assert selection["winner"]["volume_mm3"] == 12000.0
    assert selection["mesh_converged"] is False
    assert selection["winner"]["mesh_converged"] is False
    assert "smallest feasible volume" in selection["statement"]


def test_infeasible_and_failed_samples_are_skipped():
    too_stressed = _solved(4.0, 2.0, 1000.0, 300.0)
    failed = {
        "status": "failed",
        "failure_code": "request_invalid",
        "thickness_mm": 3.0,
        "fillet_radius_mm": 1.0,
        "decision_metric": None,
        "estimated_safety_factor": None,
        "mesh_converged": False,
    }
    ok = _solved(8.0, 4.0, 5000.0, 40.0)
    assert is_feasible(too_stressed, 2.0) is False
    assert too_stressed["elastic_assumption_exceeded"] is True
    assert failed["estimated_safety_factor"] is None
    selection = select_smallest([too_stressed, failed, ok], 2.0)
    assert selection["winner"]["thickness_mm"] == 8.0
    assert selection["feasible_count"] == 1


def test_missed_target_names_the_miss():
    iterations = [_solved(5.0, 3.0, 17000.0, 40.0), _solved(8.0, 4.0, 24000.0, 20.0)]
    selection = select_smallest(iterations, 100.0)
    assert selection["target_met"] is False
    assert selection["winner"] is None
    assert selection["statement"] == "target was not met"
    assert selection["mesh_converged"] is False


def test_different_mesh_winners_stay_unconverged():
    coarse = select_smallest([_solved(4.0, 2.0, 1000.0, 40.0)], 2.0)
    fine = select_smallest([_solved(8.0, 4.0, 2000.0, 40.0)], 2.0)
    coarse["element_size_mm"] = 5.0
    fine["element_size_mm"] = 2.5
    compared = compare_winners(coarse, fine)
    assert compared["winners_match"] is False
    assert compared["mesh_converged"] is False
    assert compared["winners"] == [[4.0, 2.0], [8.0, 4.0]]


def _load(name: str) -> dict:
    return json.loads((STUDIES / name).read_text(encoding="utf-8"))


def test_stored_phase3_search_matches_the_selector():
    coarse = _load("phase3_size-5.json")
    fine = _load("phase3_size-2.5.json")
    compared = _load("phase3_comparison.json")
    selections = {}
    for payload in (coarse, fine):
        assert len(payload["iterations"]) >= 3
        for selection in payload["selections"]:
            rebuilt = select_smallest(payload["iterations"], selection["target_safety_factor"])
            rebuilt["element_size_mm"] = payload["element_size_mm"]
            assert selection == rebuilt
            selections[(payload["element_size_mm"], selection["target_safety_factor"])] = selection
    low = selections[(5.0, 2.0)]
    high = selections[(5.0, 100.0)]
    assert low["target_met"] is True
    assert low["winner"]["thickness_mm"] == 4.0
    assert low["winner"]["fillet_radius_mm"] == 2.0
    assert low["winner"]["volume_mm3"] == 13788.672587712816
    assert low["mesh_converged"] is False
    assert high["target_met"] is False
    assert high["winner"] is None
    assert high["statement"] == "target was not met"
    assert fine_misses(selections[(2.5, 100.0)])
    assert compared == compare_winners(low, selections[(2.5, 2.0)])
    assert compared["winners_match"] is True
    assert compared["mesh_converged"] is False


def fine_misses(selection: dict) -> bool:
    return selection["target_met"] is False and selection["statement"] == "target was not met"
