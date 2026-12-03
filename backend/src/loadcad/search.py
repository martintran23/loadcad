"""Grid search over thickness and fillet radius.

The objective is the smallest CAD volume among feasible samples. One element
size is not a convergence study, so mesh_converged stays false.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from loadcad.geometry.bracket import BracketSpec, Hole
from loadcad.geometry.errors import GeometryError
from loadcad.jobs.store import result_record
from loadcad.materials.cards import MaterialCard, get_card
from loadcad.postprocess.decision import DECISION_METRIC
from loadcad.postprocess.safety import safety_fields
from loadcad.proof import PHASE1_BRACKET, run_bracket
from loadcad.solver.runner import SolverFailure

# Chosen before the runs: the Phase 1 thickness, one thinner wall, and one thicker
# wall. Targets are 2, below the Phase 2 factor near 10, and 100, which that
# stress level cannot meet. The runs decide whether those expectations hold.
SEARCH_SAMPLES_MM = (
    (4.0, 2.0),
    (5.0, 3.0),
    (8.0, 4.0),
)
SEARCH_ELEMENT_SIZES_MM = (5.0, 2.5)


def require_target(target: float) -> float:
    if not math.isfinite(target) or target <= 0.0:
        raise ValueError("target safety factor must be finite and positive")
    return float(target)


def search_spec(thickness_mm: float, fillet_radius_mm: float) -> BracketSpec:
    """Phase 1 envelope, holes, and load. Only thickness and fillet change."""
    return BracketSpec(
        length_mm=PHASE1_BRACKET.length_mm,
        height_mm=PHASE1_BRACKET.height_mm,
        width_mm=PHASE1_BRACKET.width_mm,
        thickness_mm=thickness_mm,
        fillet_radius_mm=fillet_radius_mm,
        holes=tuple(
            Hole(
                hole.leg,
                hole.diameter_mm,
                hole.center_across_width_mm,
                hole.center_along_leg_mm,
            )
            for hole in PHASE1_BRACKET.holes
        ),
    )


def _sample_name(thickness_mm: float, fillet_radius_mm: float) -> str:
    return f"thickness-{thickness_mm:g}-fillet-{fillet_radius_mm:g}"


def completed_iteration(record: dict[str, object], card: MaterialCard) -> dict[str, object]:
    """Safety record for one finished solve. A single mesh is not converged."""
    decision = float(record["max_nodal_von_mises_mpa"])
    fields = safety_fields(
        card,
        DECISION_METRIC,
        decision,
        decision,
        False,
        "encastre_mounting_face",
        "normal_pressure",
    )
    return result_record(
        **fields,
        status="completed",
        failure_code=None,
        thickness_mm=float(record["thickness_mm"]),
        fillet_radius_mm=float(record["fillet_radius_mm"]),
        volume_mm3=float(record["volume_mm3"]),
        element_size_mm=float(record["element_size_mm"]),
        node_count=int(record["node_count"]),
        element_count=int(record["element_count"]),
        min_sicn=float(record["min_sicn"]),
        max_displacement_mm=float(record["max_displacement_mm"]),
        mesh_convergence_note=(
            "One element size is not a refinement study. mesh_converged is false."
        ),
    )


def failed_iteration(
    thickness_mm: float,
    fillet_radius_mm: float,
    code: str,
    message: str,
) -> dict[str, object]:
    return {
        "status": "failed",
        "failure_code": code,
        "message": message,
        "thickness_mm": float(thickness_mm),
        "fillet_radius_mm": float(fillet_radius_mm),
        "decision_metric": None,
        "estimated_safety_factor": None,
        "mesh_converged": False,
    }


def is_feasible(iteration: dict[str, object], target: float) -> bool:
    if iteration.get("status") != "completed":
        return False
    if iteration.get("elastic_assumption_exceeded") is not False:
        return False
    factor = iteration.get("estimated_safety_factor")
    if not isinstance(factor, (int, float)) or not math.isfinite(float(factor)):
        return False
    return float(factor) >= target


def select_smallest(iterations: list[dict[str, object]], target: float) -> dict[str, object]:
    """Smallest feasible volume, or an explicit miss. mesh_converged stays false."""
    target = require_target(target)
    feasible = [item for item in iterations if is_feasible(item, target)]
    selection: dict[str, object] = {
        "target_safety_factor": target,
        "evaluated_count": len(iterations),
        "feasible_count": len(feasible),
        "mesh_converged": False,
        "optimum_claim": "best evaluated sample, not a continuous global optimum",
    }
    if not feasible:
        selection["target_met"] = False
        selection["winner"] = None
        selection["statement"] = "target was not met"
        return selection
    winner = min(feasible, key=lambda item: (float(item["volume_mm3"]), float(item["thickness_mm"]), float(item["fillet_radius_mm"])))
    selection["target_met"] = True
    selection["winner"] = {
        "thickness_mm": winner["thickness_mm"],
        "fillet_radius_mm": winner["fillet_radius_mm"],
        "volume_mm3": winner["volume_mm3"],
        "estimated_safety_factor": winner["estimated_safety_factor"],
        "decision_von_mises_mpa": winner["decision_von_mises_mpa"],
        "max_nodal_von_mises_mpa": winner["max_nodal_von_mises_mpa"],
        "element_size_mm": winner["element_size_mm"],
        "mesh_converged": False,
    }
    selection["statement"] = "smallest feasible volume among the evaluated samples"
    return selection


def compare_winners(left: dict[str, object], right: dict[str, object]) -> dict[str, object]:
    """Report whether the selected sample changed with element size.

    A match is not mesh convergence. mesh_converged stays false either way.
    """
    left_winner = left["winner"]
    right_winner = right["winner"]
    left_id = _winner_id(left_winner)
    right_id = _winner_id(right_winner)
    return {
        "mesh_converged": False,
        "winners_match": left_id == right_id,
        "element_sizes_mm": [left["element_size_mm"], right["element_size_mm"]],
        "target_safety_factor": left["target_safety_factor"],
        "winners": [left_id, right_id],
        "note": (
            "mesh_converged is false. Neither winner is treated as independent "
            "of element size."
        ),
    }


def _winner_id(winner: object) -> list[float] | None:
    if not isinstance(winner, dict):
        return None
    return [float(winner["thickness_mm"]), float(winner["fillet_radius_mm"])]


def run_search(
    root: Path,
    element_size_mm: float,
    targets: tuple[float, ...],
    samples: tuple[tuple[float, float], ...] = SEARCH_SAMPLES_MM,
    material_id: str = "aluminum_6061_t6",
) -> dict[str, object]:
    if not targets:
        raise ValueError("a search needs at least one target safety factor")
    checked_targets = tuple(require_target(target) for target in targets)
    card = get_card(material_id)
    card.require_solvable()
    if card.poissons_ratio is None:
        raise ValueError(f"{card.material_id} has no Poisson ratio")
    poissons_ratio = float(card.poissons_ratio)
    iterations: list[dict[str, object]] = []
    for thickness_mm, fillet_radius_mm in samples:
        sample_root = root / _sample_name(thickness_mm, fillet_radius_mm)
        try:
            solved = run_bracket(
                sample_root,
                search_spec(thickness_mm, fillet_radius_mm),
                element_size_mm=element_size_mm,
                youngs_modulus_mpa=card.youngs_modulus_mpa,
                poissons_ratio=poissons_ratio,
                material_id=card.material_id,
                material_note=card.limitations,
            )
            solved["thickness_mm"] = thickness_mm
            solved["fillet_radius_mm"] = fillet_radius_mm
            iterations.append(completed_iteration(solved, card))
        except (GeometryError, SolverFailure, ValueError) as exc:
            iterations.append(
                failed_iteration(
                    thickness_mm,
                    fillet_radius_mm,
                    str(getattr(exc, "code", "solver_failed")),
                    str(exc),
                )
            )
    payload = {
        "model": "l_bracket_search",
        "material_id": card.material_id,
        "material_version": card.version,
        "element_size_mm": element_size_mm,
        "fixed": {
            "length_mm": PHASE1_BRACKET.length_mm,
            "height_mm": PHASE1_BRACKET.height_mm,
            "width_mm": PHASE1_BRACKET.width_mm,
            "holes": [hole.__dict__ for hole in PHASE1_BRACKET.holes],
            "force_n": 100.0,
            "direction": [0.0, 0.0, -1.0],
            "restraint": "encastre_mounting_face",
            "load_model": "normal_pressure",
        },
        "samples_mm": [{"thickness_mm": t, "fillet_radius_mm": r} for t, r in samples],
        "iterations": iterations,
        "selections": [select_smallest(iterations, target) for target in checked_targets],
    }
    for selection in payload["selections"]:
        selection["element_size_mm"] = element_size_mm
    _write(root / "summary.json", payload)
    return payload


def _write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
