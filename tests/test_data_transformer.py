"""Tests for DataTransformer."""
from datetime import date, datetime

import pytest
from redcap_migrator.migration.data_transformer import DataTransformer
from redcap_migrator.schema.metadata_analyzer import ColumnDef


class TestDataTransformer:
    def setup_method(self):
        self.t = DataTransformer()
        self.run_id = "test-run-1"
        self.ts = datetime(2024, 1, 15, 10, 0, 0)

    def _cols(self, defs):
        return [ColumnDef(name=n, sql_type=t) for n, t in defs]

    def test_string_passthrough(self):
        cols  = self._cols([("name", "String"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows  = [{"name": "Alice"}]
        out   = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["name"] == "Alice"

    def test_integer_coercion(self):
        cols = self._cols([("age", "Integer"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"age": "42"}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["age"] == 42

    def test_float_to_integer(self):
        cols = self._cols([("count", "Integer"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"count": "3.0"}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["count"] == 3

    def test_boolean_true_values(self):
        cols = self._cols([("flag", "Boolean"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        for val in ["1", "true", "yes", "y"]:
            out = self.t.transform_rows([{"flag": val}], cols, self.run_id, self.ts)
            assert out[0]["flag"] is True, f"Expected True for {val!r}"

    def test_boolean_false_values(self):
        cols = self._cols([("flag", "Boolean"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        for val in ["0", "false", "no", "n"]:
            out = self.t.transform_rows([{"flag": val}], cols, self.run_id, self.ts)
            assert out[0]["flag"] is False, f"Expected False for {val!r}"

    def test_boolean_empty_is_none(self):
        cols = self._cols([("flag", "Boolean"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        out = self.t.transform_rows([{"flag": ""}], cols, self.run_id, self.ts)
        assert out[0]["flag"] is None

    def test_date_parsing(self):
        cols = self._cols([("dob", "Date"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"dob": "1990-05-20"}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["dob"] == date(1990, 5, 20)

    def test_datetime_parsing(self):
        cols = self._cols([("ts", "DateTime"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"ts": "2024-01-15 14:30:00"}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["ts"] == datetime(2024, 1, 15, 14, 30, 0)

    def test_empty_string_becomes_none(self):
        cols = self._cols([("age", "Integer"), ("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"age": ""}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["age"] is None

    def test_system_columns_overwritten(self):
        cols = self._cols([("_migrated_at", "DateTime"), ("_migration_run_id", "String")])
        rows = [{"_migrated_at": "bad-value", "_migration_run_id": "old-id"}]
        out  = self.t.transform_rows(rows, cols, self.run_id, self.ts)
        assert out[0]["_migrated_at"] == self.ts
        assert out[0]["_migration_run_id"] == self.run_id
