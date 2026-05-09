import logging

from sqlalchemy import create_engine, inspect
from redcap_migrator.migration.runner import MigrationRunner


class FakeREDCapClient:
    def __init__(self, project):
        self.project = project

    def get_project_info(self):
        return {
            "project_id": 123,
            "project_title": "Test Project",
            "is_longitudinal": 0,
            "surveys_enabled": 0,
            "record_autonumbering_enabled": 0,
            "creation_time": "2026-05-08 00:00:00",
        }

    def get_instruments(self):
        return [
            {"instrument_name": "demo", "instrument_label": "Demographics"},
        ]

    def get_events(self):
        return [
            {"event_name": "event_1", "arm_num": 1, "arm_name": "Arm 1", "unique_event_name": "event_1_arm_1", "custom_event_label": "Event 1"},
        ]

    def get_metadata(self):
        return [
            {
                "form_name": "demographics",
                "field_name": "age",
                "field_type": "text",
                "field_label": "Age",
                "text_validation_type_or_show_slider_number": "integer",
            }
        ]

    def get_records(self, date_range_begin=None, forms=None):
        return [{"record_id": "1", "redcap_event_name": "event_1_arm_1", "redcap_repeat_instrument": "", "redcap_repeat_instance": "", "age": "42"}]


def test_dry_run_outputs_source_preview_and_does_not_write_target(monkeypatch, caplog):
    caplog.set_level(logging.INFO)

    cfg = {
        "redcap": {
            "url": "https://example.com",
            "projects": [{"name": "Test Project", "token": "ABC"}],
        },
        "target_db": {"schema": "main"},
        "migration": {"incremental": False, "batch_size": 100},
    }

    engine = create_engine("sqlite:///:memory:")

    monkeypatch.setattr("redcap_migrator.migration.runner.REDCapClient", FakeREDCapClient)

    runner = MigrationRunner(cfg, engine, dry_run=True)
    runner.run_project(cfg["redcap"]["projects"][0])

    assert "Dry run enabled; target updates will be skipped." in caplog.text
    assert "Source project info" in caplog.text
    assert "Source instruments" in caplog.text
    assert "Source events" in caplog.text
    assert "Would load 1 transformed rows into" in caplog.text
    assert "Would generate BI views" in caplog.text
    assert "Dry run complete" in caplog.text

    inspector = inspect(engine)
    assert "test_project_demographics" not in inspector.get_table_names()
