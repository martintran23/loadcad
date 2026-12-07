"""SQLite index of jobs. Mesh and result bytes stay in the job directory."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path


class JobIndex:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                part_family TEXT NOT NULL,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                failure_code TEXT,
                request_json TEXT NOT NULL,
                artifact_root TEXT NOT NULL,
                created_at TEXT NOT NULL,
                finished_at TEXT
            )
            """
        )
        self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def insert(
        self,
        job_id: str,
        part_family: str,
        request_json: str,
        artifact_root: str,
        created_at: str,
    ) -> None:
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO jobs (
                    job_id, part_family, status, stage, failure_code,
                    request_json, artifact_root, created_at, finished_at
                ) VALUES (?, ?, 'created', 'created', NULL, ?, ?, ?, NULL)
                """,
                (job_id, part_family, request_json, artifact_root, created_at),
            )
            self._connection.commit()

    def get(self, job_id: str) -> sqlite3.Row | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        return row

    def update(self, job_id: str, **fields: object) -> None:
        allowed = {"status", "stage", "failure_code", "finished_at"}
        if not fields or not set(fields).issubset(allowed):
            raise ValueError("job index update has an unknown column")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self._lock:
            self._connection.execute(
                f"UPDATE jobs SET {assignments} WHERE job_id = ?",
                (*fields.values(), job_id),
            )
            self._connection.commit()
