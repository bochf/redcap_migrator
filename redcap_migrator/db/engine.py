"""Database-agnostic SQLAlchemy engine factory."""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine

_DIALECT_DRIVERS: dict[str, str] = {
    "postgresql": "postgresql+psycopg2",
    "postgres":   "postgresql+psycopg2",
    "oracle":     "oracle+cx_oracle",
    "mssql":      "mssql+pyodbc",
    "sqlserver":  "mssql+pyodbc",
    "sqlite":     "sqlite",
}


def build_engine(cfg: dict) -> Engine:
    """
    Build a SQLAlchemy engine from the target_db config block.
    Supports postgresql, oracle, mssql, sqlite.

    Example cfg:
        dialect: postgresql
        host: localhost
        port: 5432
        database: redcap_dw
        username: migrator
        password: secret
    """
    dialect = cfg["dialect"].lower()
    driver  = _DIALECT_DRIVERS.get(dialect, dialect)

    if dialect == "sqlite":
        db_path = cfg.get("database", "redcap_migration.db")
        url = f"sqlite:///{db_path}"
    elif dialect in ("oracle", "oracle+cx_oracle"):
        # Oracle: host:port/service_name
        url = (
            f"{driver}://{cfg['username']}:{cfg['password']}"
            f"@{cfg['host']}:{cfg.get('port', 1521)}/{cfg['database']}"
        )
    elif dialect in ("mssql", "sqlserver", "mssql+pyodbc"):
        url = (
            f"{driver}://{cfg['username']}:{cfg['password']}"
            f"@{cfg['host']}:{cfg.get('port', 1433)}/{cfg['database']}"
            "?driver=ODBC+Driver+17+for+SQL+Server"
        )
    else:
        # PostgreSQL (default)
        url = (
            f"{driver}://{cfg['username']}:{cfg['password']}"
            f"@{cfg['host']}:{cfg.get('port', 5432)}/{cfg['database']}"
        )

    return sa.create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        echo=False,
    )
