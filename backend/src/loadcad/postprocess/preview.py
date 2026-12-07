"""Surface triangles and nodal von Mises for the local viewer.

The scalar uses the same von Mises function as the result record. The page
colors this array. It does not compute another stress or a safety factor.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from loadcad.jobs.store import write_json
from loadcad.meshing.c3d10 import FACE_CORNERS
from loadcad.postprocess.stress import von_mises
from loadcad.solver.frd import parse_frd, stress_components


def parse_c3d10_deck(text: str) -> tuple[dict[int, tuple[float, float, float]], dict[int, list[int]]]:
    if "*include" in text.lower():
        raise ValueError("deck contains *INCLUDE")
    nodes: dict[int, tuple[float, float, float]] = {}
    elements: dict[int, list[int]] = {}
    section: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            upper = line.upper()
            keyword = upper.split(",", 1)[0].strip()
            if keyword == "*NODE":
                section = "node"
            elif keyword == "*ELEMENT" and "C3D10" in upper:
                section = "element"
            else:
                section = None
            continue
        if section == "node":
            parts = [part.strip() for part in line.split(",")]
            nodes[int(parts[0])] = (float(parts[1]), float(parts[2]), float(parts[3]))
        elif section == "element":
            parts = [int(part.strip()) for part in line.split(",") if part.strip()]
            connectivity = parts[1:]
            if len(connectivity) != 10:
                raise ValueError("C3D10 element does not have 10 nodes")
            elements[parts[0]] = connectivity
    if not elements:
        raise ValueError("deck has no C3D10 elements")
    return nodes, elements


def boundary_corner_faces(elements: dict[int, list[int]]) -> list[tuple[int, int, int]]:
    """Corner triangles that belong to only one element."""
    seen: list[tuple[tuple[int, int, int], tuple[int, int, int]]] = []
    for connectivity in elements.values():
        corners = connectivity[:4]
        for indexes in FACE_CORNERS.values():
            triangle = (corners[indexes[0]], corners[indexes[1]], corners[indexes[2]])
            seen.append((tuple(sorted(triangle)), triangle))
    counts = Counter(key for key, _triangle in seen)
    return [triangle for key, triangle in seen if counts[key] == 1]


def stored_iteration_count(job_root: Path) -> int:
    folder = job_root / "iterations"
    if not folder.is_dir():
        return 0
    return sum(1 for child in folder.iterdir() if (child / "results" / "results.json").is_file())


def preview_from_files(inp_path: Path, frd_path: Path, iteration_count: int) -> dict[str, object]:
    nodes, elements = parse_c3d10_deck(inp_path.read_text(encoding="ascii", errors="replace"))
    stress = stress_components(parse_frd(frd_path))
    faces = boundary_corner_faces(elements)
    index_of: dict[int, int] = {}
    positions: list[list[float]] = []
    scalars: list[float] = []
    triangles: list[int] = []
    for face in faces:
        for node_id in face:
            if node_id not in index_of:
                if node_id not in nodes or node_id not in stress:
                    raise ValueError(f"surface node {node_id} has no stored stress")
                index_of[node_id] = len(positions)
                positions.append([float(value) for value in nodes[node_id]])
                scalars.append(von_mises(*stress[node_id]))
            triangles.append(index_of[node_id])
    if not scalars:
        raise ValueError("mesh has no outer surface")
    return {
        "schema_version": 1,
        "unit_length": "mm",
        "scalar_name": "nodal_von_mises_mpa",
        "scalar_unit": "MPa",
        "positions_mm": positions,
        "triangles": triangles,
        "nodal_von_mises_mpa": scalars,
        "surface_min_mpa": min(scalars),
        "surface_max_mpa": max(scalars),
        "stored_iteration_count": iteration_count,
    }


def write_preview_mesh(job_root: Path, destination: Path) -> None:
    inp = job_root / "solver" / "job.inp"
    frd = job_root / "solver" / "job.frd"
    if not inp.is_file() or not frd.is_file():
        raise ValueError("solver files are missing")
    payload = preview_from_files(inp, frd, stored_iteration_count(job_root))
    resolved = destination.resolve()
    if not resolved.is_relative_to(job_root.resolve()):
        raise ValueError("preview path escapes the job")
    write_json(resolved, payload)
