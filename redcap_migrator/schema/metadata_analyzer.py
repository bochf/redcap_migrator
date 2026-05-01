"""Parse REDCap data dictionary into SQL column/table definitions."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger(__name__)

# REDCap field_type → generic SQLAlchemy type name
FIELD_TYPE_MAP: dict[str, Optional[str]] = {
    "text":        "String",
    "notes":       "Text",
    "calc":        "String",   # calculated fields can return any value
    "dropdown":    "String",
    "radio":       "String",
    "checkbox":    None,       # expanded to per-choice Boolean columns
    "yesno":       "Boolean",
    "truefalse":   "Boolean",
    "file":        "String",   # stores filename/reference
    "slider":      "Integer",
    "descriptive": None,       # display-only, no data stored
    "sql":         "String",
}

# text_validation_type overrides the base field_type mapping
VALIDATION_TYPE_MAP: dict[str, str] = {
    "integer":               "Integer",
    "number":                "Numeric",
    "number_1dp":            "Numeric",
    "number_2dp":            "Numeric",
    "number_3dp":            "Numeric",
    "number_4dp":            "Numeric",
    "date_ymd":              "Date",
    "date_mdy":              "Date",
    "date_dmy":              "Date",
    "datetime_ymd":          "DateTime",
    "datetime_mdy":          "DateTime",
    "datetime_dmy":          "DateTime",
    "datetime_seconds_ymd":  "DateTime",
    "datetime_seconds_mdy":  "DateTime",
    "datetime_seconds_dmy":  "DateTime",
    "time":                  "Time",
    "time_mm_ss":            "Time",
    "email":                 "String",
    "phone":                 "String",
    "phone_australia":       "String",
    "zipcode":               "String",
    "postalcode_canada":     "String",
    "alpha_only":            "String",
    "mrn_10d":               "String",
    "mrn_generic":           "String",
    "signature":             "String",
}

# System columns added to every data table
SYSTEM_COLUMNS = [
    ("record_id",                 "String",   False, "REDCap record identifier"),
    ("redcap_event_name",         "String",   True,  "Longitudinal event unique name"),
    ("redcap_repeat_instrument",  "String",   True,  "Repeating instrument name"),
    ("redcap_repeat_instance",    "Integer",  True,  "Repeating instrument instance number"),
    ("redcap_data_access_group",  "String",   True,  "Data access group"),
    ("_migrated_at",              "DateTime", False, "ETL load timestamp (UTC)"),
    ("_migration_run_id",         "String",   False, "FK → migration_runs.run_id"),
]


@dataclass
class ColumnDef:
    name: str
    sql_type: str
    nullable: bool = True
    comment: Optional[str] = None

    def __post_init__(self) -> None:
        # Sanitize column name: replace spaces/hyphens, strip leading digits
        self.name = _safe_name(self.name)


@dataclass
class TableDef:
    table_name: str
    source_form: str
    project_name: str
    columns: list[ColumnDef] = field(default_factory=list)

    def column_names(self) -> set[str]:
        return {c.name for c in self.columns}


class MetadataAnalyzer:
    """
    Converts a REDCap data dictionary (list of field dicts) into
    a mapping of table_name → TableDef, one table per instrument/form.
    """

    def __init__(self, project_name: str):
        self.project_name = _safe_name(project_name)

    def analyze(self, metadata: list[dict]) -> dict[str, TableDef]:
        tables: dict[str, TableDef] = {}

        for field_def in metadata:
            form = field_def.get("form_name", "unknown")
            table_name = f"{self.project_name}_{_safe_name(form)}"

            if table_name not in tables:
                tables[table_name] = TableDef(
                    table_name=table_name,
                    source_form=form,
                    project_name=self.project_name,
                    columns=[
                        ColumnDef(name, sql_type, nullable, comment)
                        for name, sql_type, nullable, comment in SYSTEM_COLUMNS
                    ],
                )

            new_cols = self._resolve_columns(field_def)
            existing = tables[table_name].column_names()
            for col in new_cols:
                if col.name not in existing:
                    tables[table_name].columns.append(col)

        return tables

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _resolve_columns(self, field_def: dict) -> list[ColumnDef]:
        field_name  = field_def.get("field_name", "")
        field_type  = field_def.get("field_type", "text")
        validation  = field_def.get(
            "text_validation_type_or_show_slider_number", ""
        ) or ""
        label = (field_def.get("field_label") or "")[:500]

        if field_type == "descriptive":
            return []

        if field_type == "checkbox":
            return self._checkbox_columns(field_name, field_def, label)

        sql_type = (
            VALIDATION_TYPE_MAP.get(validation.strip())
            or FIELD_TYPE_MAP.get(field_type)
            or "String"
        )
        return [ColumnDef(name=field_name, sql_type=sql_type, comment=label)]

    @staticmethod
    def _checkbox_columns(
        field_name: str, field_def: dict, label: str
    ) -> list[ColumnDef]:
        """
        Checkboxes in REDCap export as <field>___<code> = 0/1.
        We create one Boolean column per choice.
        """
        choices_raw = field_def.get("select_choices_or_calculations", "") or ""
        cols: list[ColumnDef] = []
        for choice in choices_raw.split("|"):
            parts = choice.strip().split(",", 1)
            if len(parts) < 2:
                continue
            raw_code = parts[0].strip()
            code = re.sub(r"[^a-z0-9]", "_", raw_code.lower()).strip("_") or raw_code
            clabel = parts[1].strip()[:200]
            cols.append(ColumnDef(
                name=f"{field_name}___{code}",
                sql_type="Boolean",
                comment=f"{label} | {clabel}",
            ))
        # If no choices parsed, add a single fallback column
        if not cols:
            cols.append(ColumnDef(name=field_name, sql_type="String", comment=label))
        return cols


def _safe_name(name: str) -> str:
    """Convert an arbitrary string to a safe SQL identifier."""
    leading_under = name.startswith("_")
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9_]", "_", name)
    name = re.sub(r"_+", "_", name)
    # Only strip leading underscores if they weren't intentional (e.g. _migrated_at)
    if not leading_under:
        name = name.lstrip("_")
    name = name.rstrip("_")
    if name and name[0].isdigit():
        name = "f_" + name
    return name or "unknown"
