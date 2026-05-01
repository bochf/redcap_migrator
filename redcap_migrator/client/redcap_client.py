"""REDCap REST API client."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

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
        self.project = project
        self.timeout = timeout
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def get_project_info(self) -> dict:
        return self._post({"content": "project"})

    def get_metadata(self) -> list[dict]:
        return self._post({"content": "metadata"})

    def get_instruments(self) -> list[dict]:
        return self._post({"content": "instrument"})

    def get_events(self) -> list[dict]:
        """Returns [] for non-longitudinal projects."""
        try:
            result = self._post({"content": "event"})
            return result if isinstance(result, list) else []
        except REDCapAPIError as exc:
            if "longitudinal" in str(exc).lower() or "no events" in str(exc).lower():
                return []
            raise

    def get_instrument_event_mappings(self) -> list[dict]:
        try:
            result = self._post({"content": "formEventMapping"})
            return result if isinstance(result, list) else []
        except REDCapAPIError:
            return []

    def get_records(
        self,
        date_range_begin: Optional[str] = None,
        forms: Optional[list[str]] = None,
    ) -> list[dict]:
        payload: dict[str, Any] = {
            "content": "record",
            "type": "flat",
            "rawOrLabel": "raw",
            "rawOrLabelHeaders": "raw",
            "exportCheckboxLabel": "false",
            "exportSurveyFields": "true",
            "exportDataAccessGroups": "true",
        }
        if date_range_begin:
            payload["dateRangeBegin"] = date_range_begin
        if forms:
            payload["forms"] = ",".join(forms)
        result = self._post(payload)
        return result if isinstance(result, list) else []

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _post(self, payload: dict) -> Any:
        full_payload = dict(payload)
        full_payload["token"] = self.project.token
        full_payload["format"] = "json"
        full_payload["returnFormat"] = "json"

        for attempt in range(_MAX_RETRIES):
            try:
                resp = self._session.post(
                    self.project.url,
                    data=full_payload,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if attempt < _MAX_RETRIES - 1:
                    _sleep(attempt)
                    continue
                raise REDCapConnectionError(str(exc)) from exc

            if resp.status_code in _RETRY_STATUSES and attempt < _MAX_RETRIES - 1:
                log.warning(
                    "REDCap returned %s, retry %d/%d",
                    resp.status_code, attempt + 1, _MAX_RETRIES,
                )
                _sleep(attempt)
                continue

            resp.raise_for_status()
            data = resp.json()

            # REDCap returns {"error": "..."} as HTTP 200 on API errors
            if isinstance(data, dict) and "error" in data:
                raise REDCapAPIError(data["error"])

            return data

        raise REDCapConnectionError("Max retries exceeded")


def _sleep(attempt: int) -> None:
    time.sleep(_BACKOFF_BASE ** attempt)


class REDCapAPIError(Exception):
    pass


class REDCapConnectionError(Exception):
    pass
