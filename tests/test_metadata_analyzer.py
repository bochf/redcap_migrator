"""Tests for metadata_analyzer."""
import pytest
from redcap_migrator.schema.metadata_analyzer import MetadataAnalyzer, _safe_name


SAMPLE_METADATA = [
    {
        "field_name": "record_id",
        "form_name": "demographics",
        "field_type": "text",
        "field_label": "Record ID",
        "text_validation_type_or_show_slider_number": "",
        "select_choices_or_calculations": "",
    },
    {
        "field_name": "dob",
        "form_name": "demographics",
        "field_type": "text",
        "field_label": "Date of Birth",
        "text_validation_type_or_show_slider_number": "date_ymd",
        "select_choices_or_calculations": "",
    },
    {
        "field_name": "age",
        "form_name": "demographics",
        "field_type": "text",
        "field_label": "Age",
        "text_validation_type_or_show_slider_number": "integer",
        "select_choices_or_calculations": "",
    },
    {
        "field_name": "sex",
        "form_name": "demographics",
        "field_type": "radio",
        "field_label": "Sex",
        "text_validation_type_or_show_slider_number": "",
        "select_choices_or_calculations": "0, Female | 1, Male | 2, Other",
    },
    {
        "field_name": "race",
        "form_name": "demographics",
        "field_type": "checkbox",
        "field_label": "Race",
        "text_validation_type_or_show_slider_number": "",
        "select_choices_or_calculations": "1, White | 2, Black | 3, Asian",
    },
    {
        "field_name": "info_text",
        "form_name": "demographics",
        "field_type": "descriptive",
        "field_label": "Some instructions",
        "text_validation_type_or_show_slider_number": "",
        "select_choices_or_calculations": "",
    },
    {
        "field_name": "bp_systolic",
        "form_name": "vitals",
        "field_type": "text",
        "field_label": "Systolic BP",
        "text_validation_type_or_show_slider_number": "integer",
        "select_choices_or_calculations": "",
    },
]


class TestMetadataAnalyzer:
    def setup_method(self):
        self.analyzer = MetadataAnalyzer("test_project")

    def test_produces_one_table_per_form(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        assert "test_project_demographics" in tables
        assert "test_project_vitals" in tables
        assert len(tables) == 2

    def test_descriptive_fields_excluded(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        col_names = tables["test_project_demographics"].column_names()
        assert "info_text" not in col_names

    def test_date_validation_maps_to_date(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        cols = {c.name: c for c in tables["test_project_demographics"].columns}
        assert cols["dob"].sql_type == "Date"

    def test_integer_validation_maps_to_integer(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        cols = {c.name: c for c in tables["test_project_demographics"].columns}
        assert cols["age"].sql_type == "Integer"

    def test_checkbox_expands_to_per_choice_columns(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        col_names = tables["test_project_demographics"].column_names()
        # Checkbox columns are named <field>___<code> before safe_name processing
        # After processing: race___1 → race_1, race___2 → race_2, etc.
        assert "race_1" in col_names
        assert "race_2" in col_names
        assert "race_3" in col_names
        assert "race" not in col_names  # base field should not appear

    def test_system_columns_present(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        col_names = tables["test_project_demographics"].column_names()
        assert "record_id" in col_names
        assert "_migrated_at" in col_names
        assert "_migration_run_id" in col_names

    def test_no_duplicate_columns(self):
        tables = self.analyzer.analyze(SAMPLE_METADATA)
        for table_def in tables.values():
            names = [c.name for c in table_def.columns]
            assert len(names) == len(set(names)), "Duplicate column names found"


class TestSafeName:
    def test_spaces_replaced(self):
        assert _safe_name("my field") == "my_field"

    def test_special_chars_replaced(self):
        assert _safe_name("field-name!") == "field_name"

    def test_leading_digit_prefixed(self):
        assert _safe_name("1field").startswith("f_")

    def test_uppercase_lowered(self):
        assert _safe_name("MyField") == "myfield"
