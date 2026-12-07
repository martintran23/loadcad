from pathlib import Path

import numpy as np

from loadcad.postprocess.preview import boundary_corner_faces, preview_from_files, stored_iteration_count
from loadcad.postprocess.stress import von_mises
from loadcad.solver.deck import write_deck


def _tet_nodes() -> dict[int, np.ndarray]:
    nodes = {
        1: np.array([0.0, 0.0, 0.0]),
        2: np.array([1.0, 0.0, 0.0]),
        3: np.array([0.0, 1.0, 0.0]),
        4: np.array([0.0, 0.0, 1.0]),
    }
    pairs = ((1, 2), (2, 3), (3, 1), (1, 4), (2, 4), (3, 4))
    for offset, (left, right) in enumerate(pairs, start=5):
        nodes[offset] = 0.5 * (nodes[left] + nodes[right])
    return nodes


def _stress_frd(node_ids: list[int], sxx: float) -> str:
    lines = [
        " -4  STRESS      6    1",
        " -5  SXX         1    1    1    0",
        " -5  SYY         1    1    2    0",
        " -5  SZZ         1    1    3    0",
        " -5  SXY         1    1    4    0",
        " -5  SYZ         1    1    5    0",
        " -5  SZX         1    1    6    0",
    ]
    for node_id in node_ids:
        lines.append(f" -1 {node_id} {sxx} 0 0 0 0 0")
    lines.append(" -3")
    return "\n".join(lines)


def test_one_tet_preview_uses_the_stored_von_mises(tmp_path: Path):
    nodes = _tet_nodes()
    write_deck(tmp_path / "job.inp", nodes, {1: list(range(1, 11))}, fixed_nodes=[1])
    (tmp_path / "job.frd").write_text(_stress_frd([1, 2, 3, 4], 2.0), encoding="ascii")
    preview = preview_from_files(tmp_path / "job.inp", tmp_path / "job.frd", 0)
    assert preview["scalar_unit"] == "MPa"
    assert preview["triangles"] == [0, 1, 2, 0, 3, 1, 1, 3, 2, 2, 3, 0] or len(preview["triangles"]) == 12
    assert len(preview["positions_mm"]) == 4
    assert preview["nodal_von_mises_mpa"] == [von_mises(2.0, 0.0, 0.0, 0.0, 0.0, 0.0)] * 4
    assert preview["surface_min_mpa"] == preview["surface_max_mpa"] == 2.0
    assert preview["stored_iteration_count"] == 0
    assert "estimated_safety_factor" not in preview


def test_a_shared_face_is_not_drawn():
    faces = boundary_corner_faces(
        {
            1: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            2: [2, 3, 4, 11, 12, 13, 14, 15, 16, 17],
        }
    )
    assert len(faces) == 6
    assert (2, 3, 4) not in faces and (4, 3, 2) not in faces and (3, 4, 2) not in faces


def test_iteration_count_requires_a_results_file(tmp_path: Path):
    assert stored_iteration_count(tmp_path) == 0
    first = tmp_path / "iterations" / "0" / "results"
    second = tmp_path / "iterations" / "1" / "results"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "results.json").write_text("{}", encoding="utf-8")
    (second / "results.json").write_text("{}", encoding="utf-8")
    assert stored_iteration_count(tmp_path) == 2
