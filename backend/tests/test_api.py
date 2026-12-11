import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

import loadcad.api.app as api_app
from loadcad.api.app import create_app
from loadcad.jobs.store import prepare_job, result_record, write_json
from loadcad.paths import ccx_executable
from loadcad.solver.deck import write_deck
from loadcad.solver.runner import SolverFailure

ccx = pytest.mark.skipif(ccx_executable() is None, reason="CalculiX ccx_static.exe is not available")


def test_importing_the_api_does_not_build_the_default_app():
    assert "app" not in vars(api_app)
    assert api_app._default_app is None


@pytest.fixture
def client(tmp_path):
    application = create_app(tmp_path / "jobs", tmp_path / "jobs.sqlite")
    with TestClient(application) as http:
        yield http


def _beam(**overrides):
    body = {
        "schema_version": 1,
        "length_mm": 40.0,
        "width_mm": 10.0,
        "height_mm": 10.0,
        "force_N": 100.0,
        "element_size_mm": 8.0,
        "direction": [0.0, 0.0, -1.0],
        "notes": "stored only",
    }
    body.update(overrides)
    return body


def _bracket(**overrides):
    body = {
        "schema_version": 1,
        "part_family": "l_bracket",
        "geometry": {
            "length_mm": 60.0,
            "height_mm": 60.0,
            "width_mm": 30.0,
            "thickness_mm": 5.0,
            "fillet_radius_mm": 3.0,
            "holes": [],
        },
        "material_id": "aluminum_6061_t6",
        "load_case": {
            "type": "normal_pressure_on_face",
            "face_role": "horizontal_top",
            "force_N": 100.0,
            "direction": [0.0, 0.0, -1.0],
            "gravity": False,
        },
        "boundary_condition": {
            "type": "encastre_mounting_face",
            "face_role": "mounting_outer",
            "dofs": [1, 2, 3],
        },
        "target_safety_factor": 2.0,
        "search": None,
        "notes": "do not put this in the deck",
    }
    body.update(overrides)
    return body


def _wait(http: TestClient, job_id: str, timeout_s: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout_s
    last = {}
    while time.monotonic() < deadline:
        response = http.get(f"/jobs/{job_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] in {"completed", "failed"}:
            return last
        time.sleep(0.02)
    raise AssertionError(last)


def test_worker_stops_when_the_client_closes(tmp_path):
    application = create_app(tmp_path / "jobs", tmp_path / "jobs.sqlite")
    with TestClient(application):
        thread = application.state.worker._thread
        assert thread.is_alive()
    assert not thread.is_alive()


def test_bad_direction_and_nonfinite_input_do_not_start_the_solver(client, monkeypatch):
    calls = []
    monkeypatch.setattr("loadcad.api.worker.run_beam", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr("loadcad.api.worker.run_bracket", lambda *args, **kwargs: calls.append(args))
    sideways = client.post("/jobs/beam", json=_beam(direction=[1.0, 0.0, 0.0]))
    assert sideways.status_code == 422
    raw = client.post(
        "/jobs/beam",
        content=json.dumps(_beam(length_mm=float("nan"))),
        headers={"content-type": "application/json"},
    )
    assert raw.status_code == 422
    infinite_body = _bracket()
    infinite_body["load_case"]["force_N"] = float("inf")
    rejected = client.post(
        "/jobs",
        content=json.dumps(infinite_body),
        headers={"content-type": "application/json"},
    )
    assert rejected.status_code == 422
    assert client.post("/jobs", json=_bracket(geometry={**_bracket()["geometry"], "fillet_radius_mm": 0.0})).status_code == 422
    assert client.post("/jobs", json=_bracket(material_id="prusament_pla")).status_code == 422
    assert client.post("/jobs", json=_bracket(search={"thickness_mm": [4, 8]})).status_code == 422
    extra = _beam()
    extra["include"] = "*INCLUDE, INPUT=secret.inp"
    assert client.post("/jobs/beam", json=extra).status_code == 422
    time.sleep(0.05)
    assert calls == []


def test_jobs_run_one_at_a_time(client, monkeypatch):
    state = {"active": 0, "max": 0}
    lock = threading.Lock()

    def fake_beam(root, spec=None):
        with lock:
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
        time.sleep(0.15)
        with lock:
            state["active"] -= 1
        return {"solver_status": "completed"}

    monkeypatch.setattr("loadcad.api.worker.run_beam", fake_beam)
    first = client.post("/jobs/beam", json=_beam()).json()["job_id"]
    second = client.post("/jobs/beam", json=_beam()).json()["job_id"]
    assert _wait(client, first)["status"] == "completed"
    assert _wait(client, second)["status"] == "completed"
    assert state["max"] == 1


def test_download_does_not_follow_a_stored_path_outside_the_job(client, tmp_path, monkeypatch):
    decoy_root = tmp_path / "outside"
    decoy = decoy_root / "geometry"
    decoy.mkdir(parents=True)
    (decoy / "beam.step").write_bytes(b"SECRET")
    monkeypatch.setattr("loadcad.api.worker.run_beam", lambda root, spec=None: None)
    job_id = client.post("/jobs/beam", json=_beam()).json()["job_id"]
    assert _wait(client, job_id)["status"] == "completed"
    index = client.app.state.index
    with index._lock:
        index._connection.execute(
            "UPDATE jobs SET artifact_root = ? WHERE job_id = ?",
            (str(decoy_root), job_id),
        )
        index._connection.commit()
    response = client.get(f"/jobs/{job_id}/artifacts/step")
    assert response.status_code == 404
    assert b"SECRET" not in response.content


def test_notes_stay_out_of_the_runner_arguments(client, monkeypatch):
    seen = []

    def fake_bracket(*args, **kwargs):
        seen.append((args, kwargs))
        return {"solver_status": "completed"}

    monkeypatch.setattr("loadcad.api.worker.run_bracket", fake_bracket)
    job_id = client.post("/jobs", json=_bracket()).json()["job_id"]
    assert _wait(client, job_id)["status"] == "completed"
    text = repr(seen)
    assert "do not put this in the deck" not in text
    assert seen[0][1]["material_id"] == "aluminum_6061_t6"


def _write_tiny_solve(root, spec=None):
    paths = prepare_job(root)
    nodes = {
        1: np.array([0.0, 0.0, 0.0]),
        2: np.array([1.0, 0.0, 0.0]),
        3: np.array([0.0, 1.0, 0.0]),
        4: np.array([0.0, 0.0, 1.0]),
    }
    for offset, (left, right) in enumerate(((1, 2), (2, 3), (3, 1), (1, 4), (2, 4), (3, 4)), start=5):
        nodes[offset] = 0.5 * (nodes[left] + nodes[right])
    write_deck(paths["solver"] / "job.inp", nodes, {1: list(range(1, 11))}, fixed_nodes=[1])
    lines = [
        " -4  STRESS      6    1",
        " -5  SXX         1    1    1    0",
        " -5  SYY         1    1    2    0",
        " -5  SZZ         1    1    3    0",
        " -5  SXY         1    1    4    0",
        " -5  SYZ         1    1    5    0",
        " -5  SZX         1    1    6    0",
    ]
    for node_id in (1, 2, 3, 4):
        lines.append(f" -1 {node_id} 2 0 0 0 0 0")
    lines.append(" -3")
    (paths["solver"] / "job.frd").write_text("\n".join(lines), encoding="ascii")
    write_json(
        paths["results"] / "results.json",
        result_record(
            solver_status="completed",
            max_nodal_von_mises_mpa=2.0,
            material_note="Benchmark modulus only. Not an approved material card.",
        ),
    )


def test_preview_downloads_server_nodal_values(client, monkeypatch):
    monkeypatch.setattr("loadcad.api.worker.run_beam", _write_tiny_solve)
    job_id = client.post("/jobs/beam", json=_beam()).json()["job_id"]
    assert _wait(client, job_id)["status"] == "completed"
    preview = client.get(f"/jobs/{job_id}/artifacts/preview")
    assert preview.status_code == 200
    body = preview.json()
    assert body["nodal_von_mises_mpa"] == [2.0, 2.0, 2.0, 2.0]
    assert body["scalar_unit"] == "MPa"
    assert body["stored_iteration_count"] == 0
    assert "estimated_safety_factor" not in body
    results = client.get(f"/jobs/{job_id}/artifacts/results").json()
    assert results["estimated_safety_factor"] is None
    assert results["disclaimer"].startswith("Simulated linear-elastic candidate")


def test_completed_job_downloads_stl_and_a_summary_without_a_safety_factor(client, monkeypatch):
    def write_files(root, spec=None):
        paths = prepare_job(root)
        (paths["geometry"] / "beam.stl").write_bytes(b"stl-bytes")
        (paths["geometry"] / "export.json").write_text(
            json.dumps(
                {
                    "step_unit": "mm",
                    "stl_coordinate_unit": "mm",
                    "stl_file_has_unit_field": False,
                    "stl_linear_deflection_mm": 0.001,
                    "stl_angular_tolerance_rad": 0.1,
                }
            ),
            encoding="utf-8",
        )
        (paths["solver"] / "job.inp").write_text("*NODE\n", encoding="ascii")
        write_json(
            paths["results"] / "results.json",
            result_record(
                solver_status="completed",
                max_nodal_von_mises_mpa=2.0,
                element_size_mm=8.0,
                material_note="Benchmark modulus only. Not an approved material card.",
            ),
        )

    monkeypatch.setattr("loadcad.api.worker.run_beam", write_files)
    job_id = client.post("/jobs/beam", json=_beam(notes="do not copy this note")).json()["job_id"]
    assert _wait(client, job_id)["status"] == "completed"
    stl = client.get(f"/jobs/{job_id}/artifacts/stl")
    assert stl.status_code == 200
    assert stl.headers["content-type"].startswith("model/stl")
    assert stl.content == b"stl-bytes"
    summary = client.get(f"/jobs/{job_id}/artifacts/summary")
    assert summary.status_code == 200
    text = summary.text
    assert "Safety factor: not stored" in text
    assert "Decision metric: not stored" in text
    assert "Stored nodal peak, MPa: 2.0" in text
    assert "solver/job.inp" in text
    assert "geometry/beam.stl" in text
    assert "The STL file has no unit field." in text
    assert "do not copy this note" not in text
    assert "Simulated linear-elastic candidate" in text


def test_failed_job_does_not_return_a_plot(client, monkeypatch):
    def fail(root, spec=None):
        raise SolverFailure("solver_failed", "mesh rejected")

    monkeypatch.setattr("loadcad.api.worker.run_beam", fail)
    job_id = client.post("/jobs/beam", json=_beam()).json()["job_id"]
    status = _wait(client, job_id)
    assert status["status"] == "failed"
    assert status["failure_code"] == "solver_failed"
    preview = client.get(f"/jobs/{job_id}/artifacts/preview")
    assert preview.status_code == 409
    assert preview.json()["detail"]["failure_code"] == "solver_failed"
    assert client.get(f"/jobs/{job_id}/artifacts/stl").status_code == 409
    assert client.get(f"/jobs/{job_id}/artifacts/summary").status_code == 409


@ccx
def test_http_client_downloads_beam_step_and_results(client):
    created = client.post("/jobs/beam", json=_beam(notes="benchmark note"))
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    status = _wait(client, job_id, timeout_s=180.0)
    assert status["status"] == "completed"
    assert status["failure_code"] is None
    step = client.get(f"/jobs/{job_id}/artifacts/step")
    results = client.get(f"/jobs/{job_id}/artifacts/results")
    assert step.status_code == 200
    assert b"MILLI" in step.content
    body = results.json()
    assert body["solver_status"] == "completed"
    assert body["decision_metric"] is None
    assert body["estimated_safety_factor"] is None
    assert "benchmark note" not in results.text
