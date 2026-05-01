# REDCap → RDBMS Migrator

A database-agnostic Python tool that migrates REDCap project data into any
relational database (PostgreSQL, Oracle, SQL Server, SQLite) with automatic
schema creation, incremental loads, and BI-ready views.

---

## Features

- **Project-independent** — configure any number of REDCap projects in `config.yaml`
- **Dynamic schema** — tables and columns are created from the REDCap data dictionary automatically
- **Auto schema evolution** — new fields added in REDCap are automatically added as columns (never drops)
- **Incremental loads** — only copies records modified since the last run; checkpoints are persisted
- **Database-agnostic** — uses SQLAlchemy; supports PostgreSQL, Oracle, SQL Server, SQLite
- **BI-ready** — one table per REDCap instrument, plus generated views joining event/project metadata
- **Reference tables** — `redcap_projects`, `redcap_events`, `redcap_instruments`, `redcap_metadata_log`
- **Audit trail** — `migration_runs` and `migration_checkpoints` tables track every run

---

## Quick Start

### 1. Install

```bash
git clone <repo>
cd redcap_migrator
pip install -e ".[postgresql]"
```

Or with requirements.txt:

```bash
pip install -r requirements.txt
```

### 2. Configure

```bash
cp config/config.yaml config/config.yaml   # already exists
cp .env.example .env                        # fill in secrets
```

Edit `config/config.yaml`:

```yaml
redcap:
  url: "https://redcap.yourinstitution.edu/api/"
  projects:
    - token: "YOUR_API_TOKEN"
      name: "study_covid"

target_db:
  dialect: "postgresql"   # postgresql | oracle | mssql | sqlite
  host: "localhost"
  port: 5432
  database: "redcap_dw"
  username: "migrator"
  password: "secret"
  schema: "redcap"

migration:
  incremental: true
  batch_size: 500
  log_level: "INFO"
```

### 3. Initialize the database

Creates all system/tracking tables:

```bash
redcap-migrate --config config/config.yaml init
```

### 4. Run migration

```bash
# All projects (incremental)
redcap-migrate run

# Specific project
redcap-migrate run --project study_covid

# Force full reload
redcap-migrate run --full
```

### 5. Check status

```bash
redcap-migrate status
redcap-migrate status --project study_covid --limit 5
```

---

## Database Layout

After migration, your target DB will contain:

### System tables
| Table | Contents |
|---|---|
| `redcap_projects` | Project metadata (title, settings) |
| `redcap_instruments` | Instrument list per project |
| `redcap_events` | Longitudinal event definitions |
| `redcap_metadata_log` | Versioned data dictionary snapshots |
| `migration_runs` | One row per migration execution |
| `migration_checkpoints` | Last successful run per project+form |

### Data tables (auto-created)
One table per REDCap instrument, named `<project>_<form>`:

| Column | Source |
|---|---|
| `record_id` | REDCap record identifier |
| `redcap_event_name` | Longitudinal event (null for classic) |
| `redcap_repeat_instrument` | Repeating instrument name |
| `redcap_repeat_instance` | Repeat instance number |
| `<field_name>` | One column per REDCap field |
| `_migrated_at` | ETL load timestamp |
| `_migration_run_id` | FK to `migration_runs` |

### BI views
A view `v_<project>_<form>` is created for each data table, joining in
event labels and arm names for easier reporting.

---

## Type Mapping

| REDCap validation | SQL type |
|---|---|
| `integer` | INTEGER |
| `number` / `number_Ndp` | NUMERIC(18,4) |
| `date_ymd` / `date_mdy` | DATE |
| `datetime_*` | DATETIME |
| `time` | TIME |
| `yesno` / `truefalse` | BOOLEAN |
| `checkbox` fields | One BOOLEAN column per choice (`field___code`) |
| Everything else | VARCHAR(512) |

---

## Running Tests

```bash
pytest tests/ -v
```

---

## Supported Databases

| Database | Dialect value | Extra package |
|---|---|---|
| PostgreSQL | `postgresql` | `psycopg2-binary` |
| Oracle | `oracle` | `cx_Oracle` |
| SQL Server | `mssql` | `pyodbc` |
| SQLite | `sqlite` | (built-in) |

---

## Environment Variable Substitution

`config.yaml` supports `${ENV_VAR}` syntax:

```yaml
target_db:
  password: "${DB_PASSWORD}"
```

Set values in `.env` or your shell environment.

---

## Scheduling

Run via cron, Airflow, or any scheduler:

```bash
# crontab: daily at 2am
0 2 * * * cd /opt/redcap_migrator && redcap-migrate run >> /var/log/redcap_migrate.log 2>&1
```
