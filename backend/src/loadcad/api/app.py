"""Local FastAPI app. Bind it to 127.0.0.1. It is not a hosted service."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from loadcad.api.db import JobIndex
from loadcad.api.models import BeamRequestModel, DesignRequestModel
from loadcad.api.worker import JobWorker
from loadcad.geometry.bracket import BracketSpec, Hole, validate_bracket
from loadcad.geometry.errors import GeometryError
from loadcad.materials.cards import MaterialError, get_card
from loadcad.paths import repo_root
from loadcad.postprocess.preview import write_preview_mesh
from loadcad.postprocess.summary import write_results_summary

_default_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:
    """Open the default database when uvicorn loads `app`, not on import."""
    global _default_app
    if name != "app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if _default_app is None:
        _default_app = create_app()
    return _default_app


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bracket_spec(request: DesignRequestModel) -> BracketSpec:
    geometry = request.geometry
    return BracketSpec(
        length_mm=geometry.length_mm,
        height_mm=geometry.height_mm,
        width_mm=geometry.width_mm,
        thickness_mm=geometry.thickness_mm,
        fillet_radius_mm=geometry.fillet_radius_mm,
        holes=tuple(
            Hole(
                hole.leg,
                hole.diameter_mm,
                hole.center_across_width_mm,
                hole.center_along_leg_mm,
            )
            for hole in geometry.holes
        ),
    )


def create_app(artifact_root: Path | None = None, db_path: Path | None = None) -> FastAPI:
    root = artifact_root or (repo_root() / "artifacts" / "api" / "jobs")
    database = db_path or (repo_root() / "artifacts" / "api" / "jobs.sqlite")
    index = JobIndex(database)
    worker = JobWorker(index)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        root.mkdir(parents=True, exist_ok=True)
        worker.start()
        try:
            yield
        finally:
            worker.close()
            index.close()

    app = FastAPI(title="LoadCAD", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def reject_invalid_request(request, exc: RequestValidationError) -> JSONResponse:
        # The default handler echoes `input`, and a non-finite value is not JSON.
        return JSONResponse(status_code=422, content={"failure_code": "request_invalid"})

    app.state.index = index
    app.state.worker = worker
    app.state.artifact_root = root

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/jobs/beam", status_code=202)
    def submit_beam(request: BeamRequestModel) -> dict[str, str]:
        payload = request.model_dump(mode="json")
        payload["part_family"] = "rectangular_cantilever"
        return _enqueue(app, "rectangular_cantilever", payload)

    @app.post("/jobs", status_code=202)
    def submit_bracket(request: DesignRequestModel) -> dict[str, str]:
        try:
            validate_bracket(_bracket_spec(request))
            get_card(request.material_id).require_solvable()
        except (GeometryError, MaterialError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"failure_code": exc.code, "message": str(exc)},
            ) from exc
        return _enqueue(app, "l_bracket", request.model_dump(mode="json"))

    @app.get("/jobs/{job_id}")
    def job_status(job_id: str) -> dict[str, object]:
        row = _row(app, job_id)
        return {
            "job_id": row["job_id"],
            "part_family": row["part_family"],
            "status": row["status"],
            "stage": row["stage"],
            "failure_code": row["failure_code"],
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
        }

    @app.get("/jobs/{job_id}/artifacts/{kind}")
    def download(job_id: str, kind: str) -> FileResponse:
        if kind not in {"step", "stl", "results", "preview", "summary"}:
            raise HTTPException(status_code=404, detail="unknown artifact")
        row = _row(app, job_id)
        if row["status"] != "completed":
            raise HTTPException(
                status_code=409,
                detail={"status": row["status"], "failure_code": row["failure_code"]},
            )
        job_root = (app.state.artifact_root / job_id).resolve()
        if kind == "preview":
            path = (job_root / "results" / "preview_mesh.json").resolve()
            if not path.is_file():
                try:
                    write_preview_mesh(job_root, path)
                except (OSError, ValueError) as exc:
                    raise HTTPException(
                        status_code=404,
                        detail={"failure_code": "result_unreadable"},
                    ) from exc
        elif kind == "summary":
            path = (job_root / "results" / "summary.txt").resolve()
            if not path.is_file():
                try:
                    write_results_summary(job_root, path)
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    raise HTTPException(
                        status_code=404,
                        detail={"failure_code": "result_unreadable"},
                    ) from exc
        else:
            path = _artifact(job_root, str(row["part_family"]), kind).resolve()
        if not path.is_relative_to(job_root) or not path.is_file():
            raise HTTPException(status_code=404, detail="artifact is missing")
        if kind == "step":
            media = "application/step"
        elif kind == "stl":
            media = "model/stl"
        elif kind == "summary":
            media = "text/plain"
        else:
            media = "application/json"
        return FileResponse(path, media_type=media, filename=path.name)

    return app


def _enqueue(app: FastAPI, part_family: str, payload: dict[str, object]) -> dict[str, str]:
    job_id = uuid.uuid4().hex
    artifact_root = app.state.artifact_root / job_id
    artifact_root.mkdir(parents=True, exist_ok=False)
    app.state.index.insert(
        job_id,
        part_family,
        json.dumps(payload),
        str(artifact_root),
        _now(),
    )
    app.state.worker.submit(job_id)
    return {"job_id": job_id, "status": "created"}


def _row(app: FastAPI, job_id: str):
    if len(job_id) != 32 or any(character not in "0123456789abcdef" for character in job_id):
        raise HTTPException(status_code=404, detail="job not found")
    row = app.state.index.get(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="job not found")
    return row


def _artifact(root: Path, part_family: str, kind: str) -> Path:
    if kind == "results":
        return root / "results" / "results.json"
    suffix = "stl" if kind == "stl" else "step"
    stem = "beam" if part_family == "rectangular_cantilever" else "bracket"
    return root / "geometry" / f"{stem}.{suffix}"
