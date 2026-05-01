"""Transform raw REDCap API records into DB-ready rows."""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Optional

log = logging.getLogger(__name__)

_TRUE_VALUES  = {"1", "true", "yes", "y"}
_FALSE_VALUES = {"0", "false", "no", "n"}

_DATE_FORMATS = [
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
]


class DataTransformer:
    """
    Coerces raw string values from REDCap API into Python types
    that SQLAlchemy can safely insert into the target DB.
    """

    def transform_rows(
        self,
        rows: list[dict],
        table_columns: list,   # list[ColumnDef]
        run_id: str,
        migrated_at: datetime,
    ) -> list[dict]:
        col_type_map = {c.name: c.sql_type for c in table_columns}
        result = []
        for raw in rows:
            transformed = {}
            for col_name, sql_type in col_type_map.items():
                raw_value = raw.get(col_name)
                transformed[col_name] = self._coerce(raw_value, sql_type, col_name)
            # Overwrite system columns with known-good values
            transformed["_migrated_at"]     = migrated_at
            transformed["_migration_run_id"] = run_id
            result.append(transformed)
        return result

    # ------------------------------------------------------------------
    # Type coercion
    # ------------------------------------------------------------------

    def _coerce(self, value: Any, sql_type: str, col_name: str) -> Any:
        if value is None or value == "":
            return None
        try:
            if sql_type == "Boolean":
                return self._to_bool(value)
            if sql_type == "Integer":
                return int(float(str(value).strip()))
            if sql_type == "Numeric":
                return float(str(value).strip())
            if sql_type == "Date":
                return self._to_date(value)
            if sql_type == "DateTime":
                return self._to_datetime(value)
            if sql_type in ("String", "Text"):
                return str(value)
        except (ValueError, TypeError) as exc:
            log.debug("Type coercion failed for %s=%r: %s", col_name, value, exc)
        return str(value) if value is not None else None

    @staticmethod
    def _to_bool(value: Any) -> Optional[bool]:
        s = str(value).strip().lower()
        if s in _TRUE_VALUES:
            return True
        if s in _FALSE_VALUES:
            return False
        return None

    @staticmethod
    def _to_date(value: Any) -> Optional[date]:
        s = str(value).strip()
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _to_datetime(value: Any) -> Optional[datetime]:
        s = str(value).strip()
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        return None
