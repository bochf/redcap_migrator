"""Configuration loader with .env override support."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()


def load_config(path: str | Path) -> dict:
    """Load YAML config and substitute ${ENV_VAR} placeholders."""
    raw = Path(path).read_text()
    # Simple env-var substitution: ${VAR_NAME}
    import re
    def _sub(m: re.Match) -> str:
        return os.environ.get(m.group(1), m.group(0))
    raw = re.sub(r"\$\{([^}]+)\}", _sub, raw)
    return yaml.safe_load(raw)
