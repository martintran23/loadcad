"""A readable index of one stored job. It copies stored fields and does not recompute them."""

from __future__ import annotations

import json
from pathlib import Path

_FILES = (
    "geometry/beam.step",
    "geometry/bracket.step",
    "geometry/beam.stl",
    "geometry/bracket.stl",
    "geometry/export.json",
    "solver/job.inp",
    "solver/job.frd",
    "solver/job.dat",
    "results/results.json",
)


def _stored(value: object) -> str:
    if value is None or value == "":
        return "not stored"
    return str(value)


def summary_text(job_root: Path) -> str:
    results_path = job_root / "results" / "results.json"
    results = json.loads(results_path.read_text(encoding="utf-8"))
    if not isinstance(results, dict):
        raise ValueError("results.json is not an object")
    lines = [
        "LoadCAD results summary",
        "This file points at the stored job files. It does not recompute stress or a safety factor.",
    ]
    export_path = job_root / "geometry" / "export.json"
    if export_path.is_file():
        export = json.loads(export_path.read_text(encoding="utf-8"))
        lines.append(f"STEP unit: {export['step_unit']}")
        lines.append(
            f"STL coordinates: {export['stl_coordinate_unit']}. The STL file has no unit field."
        )
        lines.append(f"STL linear deflection, mm: {export['stl_linear_deflection_mm']}")
        lines.append(f"STL angular tolerance, rad: {export['stl_angular_tolerance_rad']}")
    else:
        lines.append("STL coordinate unit is not recorded in this job.")
    lines.append("")
    lines.append("Files")
    for relative in _FILES:
        if (job_root / relative).is_file():
            lines.append(f"- {relative}")
    lines.extend(
        [
            "",
            f"Stored nodal peak, MPa: {_stored(results.get('max_nodal_von_mises_mpa'))}",
            f"Decision metric: {_stored(results.get('decision_metric'))}",
            f"Safety factor: {_stored(results.get('estimated_safety_factor'))}",
        ]
    )
    if "element_size_mm" in results:
        lines.append(f"Element size, mm: {results['element_size_mm']}")
    if results.get("material_note"):
        lines.append(f"Material note: {results['material_note']}")
    if results.get("load_model"):
        lines.append(f"Load model: {results['load_model']}")
    lines.append(f"Disclaimer: {results.get('disclaimer', '')}")
    return "\n".join(lines) + "\n"


def write_results_summary(job_root: Path, destination: Path) -> None:
    root = job_root.resolve()
    path = destination.resolve()
    if not path.is_relative_to(root):
        raise ValueError("summary destination is outside the job")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(summary_text(root), encoding="utf-8")
