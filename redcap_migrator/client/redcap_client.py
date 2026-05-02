"""REDCap REST API client."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests
import redcap

log = logging.getLogger(__name__)

_RETRY_STATUSES = {429, 500, 502, 503, 504}
_MAX_RETRIES = 4
_BACKOFF_BASE = 2  # seconds


@dataclass
class REDCapProject:
    url: str
    token: str
    name: str


class REDCapClient:
    """Thin wrapper around the REDCap REST API."""

    def __init__(self, project: REDCapProject, timeout: int = 120):
        self._project = redcap.Project(project.url, project.token)
        self.project = project
        self.timeout = timeout
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def get_project_info(self) -> dict:
        return self._project.export_project_info(format_type="json")

    def get_metadata(self) -> list[dict]:
        return self._project.export_metadata(format_type="json")

    def get_instruments(self) -> list[dict]:
        return self._project.export_instruments(format_type="json")

    def get_instruments(self) -> list[dict]:
        return self._post({"content": "instrument"})

    def get_events(self) -> list[dict]:
        return self._project.export_events(format_type="json")

    def get_records(
        self,
        date_range_begin: Optional[str] = None,
        forms: Optional[list[str]] = None,
    ) -> list[dict]:
        return self._project.export_records(
            format_type="json",
            raw_or_label="raw",
            export_survey_fields=True,
            export_data_access_groups=True,
            date_range_begin=date_range_begin,
            forms=forms,
        )
