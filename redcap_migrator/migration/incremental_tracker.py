"""Track migration checkpoints for incremental loads."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)


class IncrementalTracker:
    """
    Persists the last successful migration timestamp per project+form.
    On subsequent runs, passes dateRangeBegin to REDCap to fetch only
    records modified since the last successful run.
    """

    def __init__(self, engine: Engine, db_schema: str):
        self.engine = engine
        self.schema = db_schema

    def get_last_run_time(
        self, project_name: str, form_name: str
    ) -> Optional[str]:
        """
        Returns ISO-format datetime string of the last successful run,
        or None if no prior run exists (triggers full load).
        """
        sql = text(f"""
            SELECT completed_at
            FROM {self.schema}.migration_checkpoints
            WHERE project_name = :project AND form_name = :form
            ORDER BY completed_at DESC
            LIMIT 1
        """)
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    sql, {"project": project_name, "form": form_name}
                ).fetchone()
            if row and row[0]:
                dt = row[0]
                if isinstance(dt, str):
                    return dt
                return dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception as exc:
            log.warning("Could not read checkpoint: %s", exc)
        return None

    def record_checkpoint(
        self,
        run_id: str,
        project_name: str,
        form_name: str,
        rows_loaded: int,
    ) -> None:
        sql = text(f"""
            INSERT INTO {self.schema}.migration_checkpoints
                (run_id, project_name, form_name, rows_loaded, completed_at)
            VALUES
                (:run_id, :project, :form, :rows, :ts)
        """)
        try:
            with self.engine.connect() as conn:
                conn.execute(sql, {
                    "run_id":  run_id,
                    "project": project_name,
                    "form":    form_name,
                    "rows":    rows_loaded,
                    "ts":      datetime.now(timezone.utc),
                })
                conn.commit()
        except Exception as exc:
            log.error("Failed to record checkpoint: %s", exc)

    def start_run(
        self, run_id: str, project_name: str, started_at: datetime
    ) -> None:
        sql = text(f"""
            INSERT INTO {self.schema}.migration_runs
                (run_id, project_name, started_at, status)
            VALUES
                (:run_id, :project, :started, 'running')
        """)
        with self.engine.connect() as conn:
            conn.execute(sql, {
                "run_id":  run_id,
                "project": project_name,
                "started": started_at,
            })
            conn.commit()

    def finish_run(
        self,
        run_id: str,
        status: str,
        rows_exported: int,
        rows_loaded: int,
        error_message: Optional[str] = None,
    ) -> None:
        sql = text(f"""
            UPDATE {self.schema}.migration_runs
            SET completed_at  = :ts,
                status        = :status,
                rows_exported = :exported,
                rows_loaded   = :loaded,
                error_message = :error
            WHERE run_id = :run_id
        """)
        with self.engine.connect() as conn:
            conn.execute(sql, {
                "ts":       datetime.now(timezone.utc),
                "status":   status,
                "exported": rows_exported,
                "loaded":   rows_loaded,
                "error":    error_message,
                "run_id":   run_id,
            })
            conn.commit()
