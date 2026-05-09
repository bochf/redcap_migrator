"""Create and auto-alter RDBMS tables from REDCap TableDef objects."""
from __future__ import annotations

import logging
from typing import Any

import sqlalchemy as sa
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from redcap_migrator.schema.metadata_analyzer import ColumnDef, TableDef

log = logging.getLogger(__name__)

# Maps our generic type names to SQLAlchemy types
_TYPE_MAP: dict[str, Any] = {
    "String":   sa.String(512),
    "Text":     sa.Text(),
    "Integer":  sa.Integer(),
    "Numeric":  sa.Numeric(18, 4),
    "Boolean":  sa.Boolean(),
    "Date":     sa.Date(),
    "DateTime": sa.DateTime(),
    "Time":     sa.Time(),
}


def _sa_type(type_name: str) -> Any:
    return _TYPE_MAP.get(type_name, sa.String(512))


class SchemaManager:
    """
    Database-agnostic schema management via SQLAlchemy.
    Supports PostgreSQL, Oracle, SQL Server, SQLite.
    Never drops or renames columns — only adds new ones.
    """

    def __init__(self, engine: Engine, db_schema: str):
        self.engine = engine
        self.db_schema = db_schema
        self._meta = sa.MetaData()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def ensure_system_tables(self) -> None:
        """Create tracking/audit tables if they don't exist."""
        self._create_schema_if_needed()
        self._meta.create_all(self.engine, tables=list(self._system_tables()))
        log.info("System tables verified.")

    def dry_run_ensure_system_tables(self) -> list[str]:
        """Describe the system tables that would be created for a dry run."""
        inspector = inspect(self.engine)
        existing = inspector.get_table_names(schema=self.db_schema)
        plan: list[str] = []

        system_table_names = {
            "migration_runs",
            "migration_checkpoints",
            "redcap_projects",
            "redcap_instruments",
            "redcap_events",
        }

        plan.append(f"Target database schema: {self.db_schema}")
        plan.append("")

        for table_name in sorted(system_table_names):
            if table_name in existing:
                plan.append(f"✓ Table {self.db_schema}.{table_name} already exists")
            else:
                plan.append(f"→ Create table {self.db_schema}.{table_name}")

        to_create = [t for t in system_table_names if t not in existing]
        plan.append("")
        if to_create:
            plan.append(f"Summary: {len(to_create)} table(s) would be created")
        else:
            plan.append("Summary: All system tables already exist")

        return plan

    def sync_table(self, table_def: TableDef) -> None:
        """Create the table or add any columns that are new in the metadata."""
        inspector = inspect(self.engine)
        existing = inspector.get_table_names(schema=self.db_schema)

        if table_def.table_name not in existing:
            self._create_data_table(table_def)
            log.info("Created table %s.%s", self.db_schema, table_def.table_name)
        else:
            added = self._add_missing_columns(table_def, inspector)
            if added:
                log.info(
                    "Added %d column(s) to %s.%s: %s",
                    len(added), self.db_schema, table_def.table_name, added,
                )

    def dry_run_sync_table(self, table_def: TableDef) -> list[str]:
        """Describe the schema changes that would be applied for a dry run."""
        inspector = inspect(self.engine)
        existing = inspector.get_table_names(schema=self.db_schema)
        plan: list[str] = []

        if table_def.table_name not in existing:
            plan.append(f"Create table {self.db_schema}.{table_def.table_name}")
            plan.append(f"Columns: {', '.join(c.name for c in table_def.columns)}")
            return plan

        existing_cols = {
            c["name"]
            for c in inspector.get_columns(table_def.table_name, schema=self.db_schema)
        }
        missing = [c.name for c in table_def.columns if c.name not in existing_cols]
        if missing:
            plan.append(
                f"Add columns to {self.db_schema}.{table_def.table_name}: {', '.join(missing)}"
            )
        else:
            plan.append(
                f"Table {self.db_schema}.{table_def.table_name} is already up to date"
            )
        return plan

    def generate_views(self, table_defs: dict[str, TableDef]) -> None:
        """Create or replace BI-friendly views (prefixed v_)."""
        for table_def in table_defs.values():
            self._create_view(table_def)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _create_schema_if_needed(self) -> None:
        dialect = self.engine.dialect.name
        if dialect in ("postgresql", "mssql"):
            with self.engine.connect() as conn:
                conn.execute(
                    text(f"CREATE SCHEMA IF NOT EXISTS {self.db_schema}")
                )
                conn.commit()
        # Oracle uses users/schemas differently; SQLite has no schema concept

    def _system_tables(self) -> list[sa.Table]:
        s = self.db_schema

        migration_runs = sa.Table(
            "migration_runs", self._meta,
            sa.Column("run_id",        sa.String(36),  primary_key=True),
            sa.Column("project_name",  sa.String(256), nullable=False),
            sa.Column("started_at",    sa.DateTime(),  nullable=False),
            sa.Column("completed_at",  sa.DateTime()),
            sa.Column("status",        sa.String(32),  nullable=False),
            sa.Column("rows_exported", sa.Integer()),
            sa.Column("rows_loaded",   sa.Integer()),
            sa.Column("error_message", sa.Text()),
            schema=s,
        )

        migration_checkpoints = sa.Table(
            "migration_checkpoints", self._meta,
            sa.Column("id",            sa.Integer(),   primary_key=True, autoincrement=True),
            sa.Column("run_id",        sa.String(36),  nullable=False),
            sa.Column("project_name",  sa.String(256), nullable=False),
            sa.Column("form_name",     sa.String(256), nullable=False),
            sa.Column("rows_loaded",   sa.Integer(),   nullable=False),
            sa.Column("completed_at",  sa.DateTime(),  nullable=False),
            schema=s,
        )

        redcap_projects = sa.Table(
            "redcap_projects", self._meta,
            sa.Column("project_name",    sa.String(256), primary_key=True),
            sa.Column("project_id",      sa.Integer()),
            sa.Column("project_title",   sa.String(512)),
            sa.Column("is_longitudinal", sa.Boolean()),
            sa.Column("surveys_enabled", sa.Boolean()),
            sa.Column("record_autonumbering_enabled", sa.Boolean()),
            sa.Column("creation_time",   sa.DateTime()),
            sa.Column("last_synced_at",  sa.DateTime()),
            schema=s,
        )

        redcap_instruments = sa.Table(
            "redcap_instruments", self._meta,
            sa.Column("id",            sa.Integer(),   primary_key=True, autoincrement=True),
            sa.Column("project_name",  sa.String(256), nullable=False),
            sa.Column("instrument_name",  sa.String(256)),
            sa.Column("instrument_label", sa.String(512)),
            schema=s,
        )

        redcap_events = sa.Table(
            "redcap_events", self._meta,
            sa.Column("id",               sa.Integer(),  primary_key=True, autoincrement=True),
            sa.Column("project_name",     sa.String(256), nullable=False),
            sa.Column("event_name",       sa.String(256)),
            sa.Column("arm_num",          sa.Integer()),
            sa.Column("arm_name",         sa.String(256)),
            sa.Column("unique_event_name", sa.String(256)),
            sa.Column("custom_event_label", sa.String(512)),
            schema=s,
        )

        redcap_metadata_log = sa.Table(
            "redcap_metadata_log", self._meta,
            sa.Column("id",            sa.Integer(),  primary_key=True, autoincrement=True),
            sa.Column("project_name",  sa.String(256), nullable=False),
            sa.Column("form_name",     sa.String(256)),
            sa.Column("field_name",    sa.String(256)),
            sa.Column("field_type",    sa.String(64)),
            sa.Column("field_label",   sa.Text()),
            sa.Column("select_choices", sa.Text()),
            sa.Column("text_validation", sa.String(128)),
            sa.Column("snapshotted_at", sa.DateTime(), nullable=False),
            schema=s,
        )

        return [
            migration_runs,
            migration_checkpoints,
            redcap_projects,
            redcap_instruments,
            redcap_events,
            redcap_metadata_log,
        ]

    def _create_data_table(self, table_def: TableDef) -> None:
        columns = [
            sa.Column(
                c.name,
                _sa_type(c.sql_type),
                nullable=c.nullable,
                comment=c.comment,
            )
            for c in table_def.columns
        ]
        table = sa.Table(
            table_def.table_name,
            self._meta,
            *columns,
            schema=self.db_schema,
        )
        self._meta.create_all(self.engine, tables=[table])

    def _add_missing_columns(
        self, table_def: TableDef, inspector: Any
    ) -> list[str]:
        existing = {
            c["name"]
            for c in inspector.get_columns(
                table_def.table_name, schema=self.db_schema
            )
        }
        added: list[str] = []
        with self.engine.connect() as conn:
            for col_def in table_def.columns:
                if col_def.name in existing:
                    continue
                sa_type_str = self._compile_type(_sa_type(col_def.sql_type))
                quoted_table = self._quote(table_def.table_name)
                quoted_col   = self._quote(col_def.name)
                sql = (
                    f"ALTER TABLE {self.db_schema}.{quoted_table} "
                    f"ADD COLUMN {quoted_col} {sa_type_str}"
                )
                conn.execute(text(sql))
                added.append(col_def.name)
            if added:
                conn.commit()
        return added

    def _create_view(self, table_def: TableDef) -> None:
        view_name = f"v_{table_def.table_name}"
        # Select all non-system columns plus key joins
        col_list = ", ".join(
            f"d.{self._quote(c.name)}"
            for c in table_def.columns
        )
        sql = f"""
        CREATE OR REPLACE VIEW {self.db_schema}.{self._quote(view_name)} AS
        SELECT
            {col_list},
            e.arm_name,
            e.custom_event_label AS event_label
        FROM {self.db_schema}.{self._quote(table_def.table_name)} d
        LEFT JOIN {self.db_schema}.redcap_events e
               ON d.redcap_event_name = e.unique_event_name
              AND e.project_name = '{table_def.project_name}'
        """
        try:
            with self.engine.connect() as conn:
                conn.execute(text(sql))
                conn.commit()
            log.info("View %s.%s created/replaced.", self.db_schema, view_name)
        except Exception as exc:
            log.warning("Could not create view %s: %s", view_name, exc)

    def _compile_type(self, sa_type: Any) -> str:
        return sa_type.compile(dialect=self.engine.dialect)

    def _quote(self, name: str) -> str:
        return f'"{name}"'
