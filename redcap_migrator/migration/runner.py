"""Main migration orchestrator."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.engine import Engine
from sqlalchemy import text

from redcap_migrator.client.redcap_client import REDCapClient, REDCapProject
from redcap_migrator.schema.metadata_analyzer import MetadataAnalyzer
from redcap_migrator.schema.schema_manager import SchemaManager
from redcap_migrator.migration.incremental_tracker import IncrementalTracker
from redcap_migrator.migration.data_transformer import DataTransformer

log = logging.getLogger(__name__)


class MigrationRunner:
    """
    Orchestrates a full migration for one or all configured REDCap projects.

    Per-project flow:
      1. Upsert project info, instruments, events into reference tables
      2. Fetch data dictionary → analyze → sync DB schema
      3. For each form: fetch records (incremental or full), transform, load
      4. Generate BI views
      5. Record run status
    """

    def __init__(self, config: dict, engine: Engine, dry_run: bool = False):
        self.cfg         = config
        self.engine      = engine
        self.db_schema   = config["target_db"]["schema"]
        self.incremental = config["migration"].get("incremental", True)
        self.batch_size  = config["migration"].get("batch_size", 500)
        self.dry_run     = dry_run

        self.schema_mgr  = SchemaManager(engine, self.db_schema)
        self.tracker     = IncrementalTracker(engine, self.db_schema)
        self.transformer = DataTransformer()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def run_all(self) -> None:
        """Run migration for every project in the config."""
        projects = self.cfg["redcap"].get("projects", [])
        if not projects:
            log.warning("No projects configured.")
            return
        for project_cfg in projects:
            self.run_project(project_cfg)

    def run_project(self, project_cfg: dict) -> None:
        project = REDCapProject(
            url=self.cfg["redcap"]["url"],
            token=project_cfg["token"],
            name=project_cfg["name"],
        )
        client  = REDCapClient(project)
        run_id  = str(uuid.uuid4())
        started = datetime.now(timezone.utc)

        log.info("=== Starting run %s for project '%s' ===", run_id, project.name)
        if not self.dry_run:
            self.tracker.start_run(run_id, project.name, started)
        else:
            log.info("[%s] Dry run enabled; target updates will be skipped.", project.name)

        total_exported = 0
        total_loaded   = 0
        error_msg: Optional[str] = None

        try:
            # 1. Reference tables
            if self.dry_run:
                self._preview_project_reference_data(client, project.name)
            else:
                self._sync_project_info(client, project.name)
                self._sync_instruments(client, project.name)
                self._sync_events(client, project.name)

            # 2. Schema sync
            log.info("[%s] Fetching metadata…", project.name)
            metadata   = client.get_metadata()
            analyzer   = MetadataAnalyzer(project.name)
            table_defs = analyzer.analyze(metadata)

            if not self.dry_run:
                self._snapshot_metadata(metadata, project.name)

            for table_def in table_defs.values():
                if self.dry_run:
                    self._preview_table_sync(table_def)
                else:
                    self.schema_mgr.sync_table(table_def)

            # 3. Data load per form
            for table_def in table_defs.values():
                form = table_def.source_form
                if self.dry_run:
                    since = None
                else:
                    since = (
                        self.tracker.get_last_run_time(project.name, form)
                        if self.incremental else None
                    )

                log.info(
                    "[%s] Loading form '%s'%s",
                    project.name, form,
                    f" (since {since})" if since else " (full load)",
                )

                records = client.get_records(
                    date_range_begin=since,
                    forms=[form],
                )
                total_exported += len(records)

                if not records:
                    log.info("[%s] No new records for '%s'.", project.name, form)
                    continue

                rows = self.transformer.transform_rows(
                    records, table_def.columns, run_id, started
                )

                if self.dry_run:
                    self._preview_records_for_dry_run(
                        project.name, table_def, records, rows
                    )
                    total_loaded += len(rows)
                else:
                    self._bulk_upsert(table_def.table_name, rows)
                    total_loaded += len(rows)

                    self.tracker.record_checkpoint(
                        run_id, project.name, form, len(rows)
                    )
                    log.info(
                        "[%s] Loaded %d rows into %s.",
                        project.name, len(rows), table_def.table_name,
                    )

            # 4. BI views
            if self.dry_run:
                self._preview_view_generation(table_defs)
            else:
                self.schema_mgr.generate_views(table_defs)

        except Exception as exc:
            error_msg = str(exc)
            log.error("[%s] Migration failed: %s", project.name, exc, exc_info=True)
            if not self.dry_run:
                self.tracker.finish_run(
                    run_id, "failed", total_exported, total_loaded, error_msg
                )
            raise

        if self.dry_run:
            log.info(
                "[%s] Dry run complete: %d source rows fetched, %d rows would be loaded. No target changes applied.",
                project.name, total_exported, total_loaded,
            )
        else:
            self.tracker.finish_run(run_id, "success", total_exported, total_loaded)
            log.info(
                "=== Run %s complete: %d exported, %d loaded ===",
                run_id, total_exported, total_loaded,
            )

    # ------------------------------------------------------------------
    # Dry run preview helpers
    # ------------------------------------------------------------------

    def _preview_project_reference_data(
        self, client: REDCapClient, project_name: str
    ) -> None:
        info = client.get_project_info()
        if isinstance(info, dict):
            log.info(
                "[%s] Source project info: id=%s title=%s",
                project_name,
                info.get("project_id"),
                info.get("project_title"),
            )
        instruments = client.get_instruments()
        self._log_preview_list(
            project_name,
            instruments,
            "instrument_name",
            "instruments",
        )
        events = client.get_events()
        self._log_preview_list(
            project_name,
            events,
            "event_name",
            "events",
        )

    def _preview_table_sync(self, table_def) -> None:
        plan = self.schema_mgr.dry_run_sync_table(table_def)
        log.info(
            "[%s] Schema plan for table %s: %s",
            table_def.project_name,
            table_def.table_name,
            "; ".join(plan) if plan else "No changes needed",
        )

    def _preview_records_for_dry_run(
        self,
        project_name: str,
        table_def,
        records: list[dict],
        rows: list[dict],
    ) -> None:
        log.info(
            "[%s] Retrieved %d raw records for form '%s' from source.",
            project_name,
            len(records),
            table_def.source_form,
        )
        self._log_preview_rows(project_name, records, "source records")
        log.info(
            "[%s] Would load %d transformed rows into %s.",
            project_name,
            len(rows),
            table_def.table_name,
        )
        self._log_preview_rows(project_name, rows, "transformed rows")

    def _preview_view_generation(self, table_defs: dict[str, object]) -> None:
        view_names = [f"v_{t.table_name}" for t in table_defs.values()]
        log.info(
            "[%s] Would generate BI views: %s",
            next(iter(table_defs.values())).project_name if table_defs else "project",
            ", ".join(view_names) if view_names else "none",
        )

    def _log_preview_list(
        self,
        project_name: str,
        items: list[dict],
        key: str,
        label: str,
        limit: int = 5,
    ) -> None:
        if not items:
            log.info("[%s] No %s found in source.", project_name, label)
            return
        names = [item.get(key, "<unknown>") for item in items[:limit]]
        log.info(
            "[%s] Source %s: %d %s. Sample: %s",
            project_name,
            label,
            len(items),
            label,
            ", ".join(str(n) for n in names),
        )
        if len(items) > limit:
            log.info("[%s] ...and %d more %s", project_name, len(items) - limit, label)

    def _log_preview_rows(
        self,
        project_name: str,
        rows: list[dict],
        label: str,
        limit: int = 5,
    ) -> None:
        if not rows:
            log.info("[%s] No %s to preview.", project_name, label)
            return
        for idx, row in enumerate(rows[:limit], start=1):
            log.info("[%s] %s %d: %s", project_name, label, idx, row)
        if len(rows) > limit:
            log.info(
                "[%s] ...and %d more %s omitted",
                project_name,
                len(rows) - limit,
                label,
            )

    # ------------------------------------------------------------------
    # Reference table helpers
    # ------------------------------------------------------------------

    def _sync_project_info(self, client: REDCapClient, project_name: str) -> None:
        info = client.get_project_info()
        if not isinstance(info, dict):
            return
        sql = text(f"""
            INSERT INTO {self.db_schema}.redcap_projects
                (project_name, project_id, project_title, is_longitudinal,
                 surveys_enabled, record_autonumbering_enabled,
                 creation_time, last_synced_at)
            VALUES
                (:name, :pid, :title, :long, :surveys, :autonumber,
                 :created, :synced)
            ON CONFLICT (project_name) DO UPDATE SET
                project_title    = EXCLUDED.project_title,
                is_longitudinal  = EXCLUDED.is_longitudinal,
                last_synced_at   = EXCLUDED.last_synced_at
        """)
        with self.engine.connect() as conn:
            try:
                conn.execute(sql, {
                    "name":       project_name,
                    "pid":        info.get("project_id"),
                    "title":      info.get("project_title"),
                    "long":       bool(info.get("is_longitudinal", 0)),
                    "surveys":    bool(info.get("surveys_enabled", 0)),
                    "autonumber": bool(info.get("record_autonumbering_enabled", 0)),
                    "created":    info.get("creation_time"),
                    "synced":     datetime.now(timezone.utc),
                })
                conn.commit()
            except Exception as exc:
                log.warning("Could not upsert project info: %s", exc)

    def _sync_instruments(self, client: REDCapClient, project_name: str) -> None:
        instruments = client.get_instruments()
        if not instruments:
            return
        # Delete and re-insert for simplicity
        with self.engine.connect() as conn:
            try:
                conn.execute(
                    text(f"DELETE FROM {self.db_schema}.redcap_instruments "
                         "WHERE project_name = :p"),
                    {"p": project_name},
                )
                for inst in instruments:
                    conn.execute(
                        text(f"""
                            INSERT INTO {self.db_schema}.redcap_instruments
                                (project_name, instrument_name, instrument_label)
                            VALUES (:project, :name, :label)
                        """),
                        {
                            "project": project_name,
                            "name":    inst.get("instrument_name"),
                            "label":   inst.get("instrument_label"),
                        },
                    )
                conn.commit()
            except Exception as exc:
                log.warning("Could not sync instruments: %s", exc)

    def _sync_events(self, client: REDCapClient, project_name: str) -> None:
        events = client.get_events()
        if not events:
            return
        with self.engine.connect() as conn:
            try:
                conn.execute(
                    text(f"DELETE FROM {self.db_schema}.redcap_events "
                         "WHERE project_name = :p"),
                    {"p": project_name},
                )
                for ev in events:
                    conn.execute(
                        text(f"""
                            INSERT INTO {self.db_schema}.redcap_events
                                (project_name, event_name, arm_num, arm_name,
                                 unique_event_name, custom_event_label)
                            VALUES
                                (:project, :name, :arm_num, :arm_name,
                                 :unique_name, :label)
                        """),
                        {
                            "project":     project_name,
                            "name":        ev.get("event_name"),
                            "arm_num":     ev.get("arm_num"),
                            "arm_name":    ev.get("arm_name"),
                            "unique_name": ev.get("unique_event_name"),
                            "label":       ev.get("custom_event_label"),
                        },
                    )
                conn.commit()
            except Exception as exc:
                log.warning("Could not sync events: %s", exc)

    def _snapshot_metadata(
        self, metadata: list[dict], project_name: str
    ) -> None:
        """Store a snapshot of the current data dictionary for auditing."""
        now = datetime.now(timezone.utc)
        with self.engine.connect() as conn:
            try:
                for field_def in metadata:
                    conn.execute(
                        text(f"""
                            INSERT INTO {self.db_schema}.redcap_metadata_log
                                (project_name, form_name, field_name, field_type,
                                 field_label, select_choices, text_validation,
                                 snapshotted_at)
                            VALUES
                                (:project, :form, :fname, :ftype,
                                 :label, :choices, :validation, :ts)
                        """),
                        {
                            "project":    project_name,
                            "form":       field_def.get("form_name"),
                            "fname":      field_def.get("field_name"),
                            "ftype":      field_def.get("field_type"),
                            "label":      (field_def.get("field_label") or "")[:500],
                            "choices":    field_def.get(
                                "select_choices_or_calculations"
                            ),
                            "validation": field_def.get(
                                "text_validation_type_or_show_slider_number"
                            ),
                            "ts": now,
                        },
                    )
                conn.commit()
            except Exception as exc:
                log.warning("Could not snapshot metadata: %s", exc)

    # ------------------------------------------------------------------
    # Bulk upsert (dialect-aware)
    # ------------------------------------------------------------------

    def _bulk_upsert(self, table_name: str, rows: list[dict]) -> None:
        if not rows:
            return
        dialect = self.engine.dialect.name
        full_table = f"{self.db_schema}.\"{table_name}\""

        for batch in _batched(rows, self.batch_size):
            if dialect == "postgresql":
                self._upsert_postgresql(full_table, batch)
            elif dialect == "sqlite":
                self._upsert_sqlite(full_table, batch)
            else:
                # Generic: delete+insert (safe for Oracle, MSSQL)
                self._upsert_delete_insert(full_table, batch)

    def _upsert_postgresql(self, full_table: str, rows: list[dict]) -> None:
        if not rows:
            return
        cols = list(rows[0].keys())
        col_list    = ", ".join(f'"{c}"' for c in cols)
        param_list  = ", ".join(f":{c}" for c in cols)
        update_set  = ", ".join(
            f'"{c}" = EXCLUDED."{c}"' for c in cols
            if c not in ("record_id", "redcap_event_name",
                         "redcap_repeat_instrument", "redcap_repeat_instance")
        )
        sql = text(f"""
            INSERT INTO {full_table} ({col_list})
            VALUES ({param_list})
            ON CONFLICT (record_id, redcap_event_name,
                         redcap_repeat_instrument, redcap_repeat_instance)
            DO UPDATE SET {update_set}
        """)
        with self.engine.connect() as conn:
            conn.execute(sql, rows)
            conn.commit()

    def _upsert_sqlite(self, full_table: str, rows: list[dict]) -> None:
        if not rows:
            return
        cols       = list(rows[0].keys())
        col_list   = ", ".join(f'"{c}"' for c in cols)
        param_list = ", ".join(f":{c}" for c in cols)
        sql = text(
            f"INSERT OR REPLACE INTO {full_table} ({col_list}) VALUES ({param_list})"
        )
        with self.engine.connect() as conn:
            conn.execute(sql, rows)
            conn.commit()

    def _upsert_delete_insert(
        self, full_table: str, rows: list[dict]
    ) -> None:
        """Portable delete+insert for Oracle, SQL Server."""
        with self.engine.connect() as conn:
            for row in rows:
                conn.execute(
                    text(f"""
                        DELETE FROM {full_table}
                        WHERE record_id = :record_id
                          AND redcap_event_name = :redcap_event_name
                          AND redcap_repeat_instrument = :redcap_repeat_instrument
                          AND redcap_repeat_instance = :redcap_repeat_instance
                    """),
                    {
                        "record_id":               row.get("record_id"),
                        "redcap_event_name":        row.get("redcap_event_name"),
                        "redcap_repeat_instrument": row.get("redcap_repeat_instrument"),
                        "redcap_repeat_instance":   row.get("redcap_repeat_instance"),
                    },
                )
                cols       = list(row.keys())
                col_list   = ", ".join(f'"{c}"' for c in cols)
                param_list = ", ".join(f":{c}" for c in cols)
                conn.execute(
                    text(f"INSERT INTO {full_table} ({col_list}) VALUES ({param_list})"),
                    row,
                )
            conn.commit()


def _batched(lst: list, size: int):
    for i in range(0, len(lst), size):
        yield lst[i : i + size]
