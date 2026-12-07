"""One solver at a time. The queue does not start a second ccx process."""

from __future__ import annotations

import json
import queue
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

from loadcad.api.db import JobIndex
from loadcad.geometry.beam import BeamSpec
from loadcad.geometry.bracket import BracketSpec, Hole
from loadcad.materials.cards import get_card
from loadcad.proof import run_beam, run_bracket

# Server setting. A request cannot choose a finer size.
BRACKET_ELEMENT_SIZE_MM = 5.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobWorker:
    def __init__(self, index: JobIndex) -> None:
        self._index = index
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="loadcad-job", daemon=True)
        self._started = False
        self._closed = False
        self._start_lock = threading.Lock()

    def start(self) -> None:
        with self._start_lock:
            if self._closed or self._started:
                return
            self._thread.start()
            self._started = True

    def close(self) -> None:
        thread: threading.Thread | None = None
        with self._start_lock:
            if self._closed:
                return
            self._closed = True
            if self._started:
                self._queue.put(None)
                thread = self._thread
        if thread is not None:
            thread.join(timeout=30)

    def submit(self, job_id: str) -> None:
        self._queue.put(job_id)

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                if job_id is None:
                    return
                self._execute(job_id)
            except Exception as exc:
                code = getattr(exc, "code", "solver_failed")
                self._mark_failed(job_id, str(code))
            finally:
                self._queue.task_done()

    def _execute(self, job_id: str) -> None:
        row = self._index.get(job_id)
        if row is None:
            return
        self._index.update(job_id, status="solving", stage="solving")
        request = json.loads(row["request_json"])
        root = Path(row["artifact_root"])
        if request["part_family"] == "rectangular_cantilever":
            run_beam(root, _beam_spec(request))
        else:
            _run_bracket(root, request)
        self._index.update(
            job_id,
            status="completed",
            stage="completed",
            failure_code=None,
            finished_at=_now(),
        )

    def _mark_failed(self, job_id: str, code: str) -> None:
        try:
            self._index.update(
                job_id,
                status="failed",
                stage="failed",
                failure_code=code,
                finished_at=_now(),
            )
        except Exception:
            traceback.print_exc()


def _beam_spec(request: dict[str, object]) -> BeamSpec:
    return BeamSpec(
        length_mm=float(request["length_mm"]),
        width_mm=float(request["width_mm"]),
        height_mm=float(request["height_mm"]),
        force_n=float(request["force_n"]),
        element_size_mm=float(request["element_size_mm"]),
    )


def _run_bracket(root: Path, request: dict[str, object]) -> None:
    geometry = request["geometry"]
    load = request["load_case"]
    assert isinstance(geometry, dict)
    assert isinstance(load, dict)
    holes = tuple(
        Hole(
            leg=str(hole["leg"]),
            diameter_mm=float(hole["diameter_mm"]),
            center_across_width_mm=float(hole["center_across_width_mm"]),
            center_along_leg_mm=float(hole["center_along_leg_mm"]),
        )
        for hole in geometry["holes"]
    )
    spec = BracketSpec(
        length_mm=float(geometry["length_mm"]),
        height_mm=float(geometry["height_mm"]),
        width_mm=float(geometry["width_mm"]),
        thickness_mm=float(geometry["thickness_mm"]),
        fillet_radius_mm=float(geometry["fillet_radius_mm"]),
        holes=holes,
    )
    card = get_card(str(request["material_id"]))
    card.require_solvable()
    if card.poissons_ratio is None:
        raise ValueError(f"{card.material_id} has no Poisson ratio")
    run_bracket(
        root,
        spec,
        force_n=float(load["force_n"]),
        direction=(float(load["direction"][0]), float(load["direction"][1]), float(load["direction"][2])),
        element_size_mm=BRACKET_ELEMENT_SIZE_MM,
        youngs_modulus_mpa=card.youngs_modulus_mpa,
        poissons_ratio=float(card.poissons_ratio),  # checked above
        material_id=card.material_id,
        material_note=card.limitations,
    )
