# Low-Level Design Document: REDCap Migrator

## 1. Detailed Design of the Project

### Overview
REDCap Migrator is a database-agnostic Python CLI tool that extracts data from REDCap projects via their REST API and loads it into relational databases (PostgreSQL, Oracle, SQL Server, SQLite). The tool supports incremental loads, automatic schema creation and evolution, and generates BI-ready views.

### Architecture
The application follows a modular architecture with clear separation of concerns:

- **CLI Layer**: Command-line interface using Click framework
- **Configuration Layer**: YAML-based configuration with environment variable substitution
- **Client Layer**: REDCap API wrapper using the `redcap` library
- **Migration Layer**: Orchestrates data extraction, transformation, and loading
- **Schema Layer**: Database schema management and metadata analysis
- **Database Layer**: SQLAlchemy-based database abstraction

### Key Components

#### CLI Module (`redcap_migrator/cli.py`)
- Entry point with Click group
- Three commands: `init`, `run`, `status`
- Loads configuration, sets up logging, builds database engine
- Passes context to subcommands

#### Configuration Module (`redcap_migrator/config.py`)
- Loads YAML configuration files
- Supports `${ENV_VAR}` placeholder substitution
- Validates configuration structure

#### Logging Setup (`redcap_migrator/logging_setup.py`)
- Configures Python logging
- Supports file and console output
- Configurable log levels

#### Database Engine (`redcap_migrator/db/engine.py`)
- Factory for SQLAlchemy engines
- Supports multiple database dialects
- Configures connection pooling and pre-ping

#### REDCap Client (`redcap_migrator/client/redcap_client.py`)
- Thin wrapper around REDCap REST API
- Methods for fetching project info, metadata, instruments, events, and records
- Supports incremental fetching with date ranges

#### Migration Runner (`redcap_migrator/migration/runner.py`)
- Main orchestrator for migration workflows
- Handles per-project migration logic
- Manages reference table synchronization
- Coordinates schema sync, data loading, and view generation

#### Schema Manager (`redcap_migrator/schema/schema_manager.py`)
- Creates and alters database tables
- Database-agnostic schema operations
- Generates BI views with metadata joins

#### Metadata Analyzer (`redcap_migrator/schema/metadata_analyzer.py`)
- Parses REDCap data dictionary into SQL table definitions
- Maps REDCap field types to SQL types
- Handles special cases like checkbox fields

#### Data Transformer (`redcap_migrator/migration/data_transformer.py`)
- Coerces raw string values from REDCap into appropriate Python types
- Handles type conversion for dates, booleans, numbers
- Adds system columns (_migrated_at, _migration_run_id)

#### Incremental Tracker (`redcap_migrator/migration/incremental_tracker.py`)
- Persists migration checkpoints
- Tracks last successful run timestamps per project+form
- Enables incremental loads by passing dateRangeBegin to REDCap API

### Data Flow
1. CLI loads configuration and initializes components
2. For each configured project:
   - Fetch REDCap metadata and analyze into table definitions
   - Sync database schema (create tables, add columns)
   - For each form: fetch records (incremental or full), transform, bulk upsert
   - Generate BI views
   - Record migration run status and checkpoints

### Database Schema
The tool creates several system tables in the configured schema:

- `migration_runs`: Audit log of each migration run
- `migration_checkpoints`: Per-form incremental checkpoints
- `redcap_projects`: Project metadata
- `redcap_instruments`: Instrument/form definitions
- `redcap_events`: Event definitions for longitudinal projects
- `redcap_metadata_log`: Snapshot of data dictionary per run

Data tables are created one per REDCap instrument, with columns derived from the data dictionary.

## 2. Relationship of Each Class

```mermaid
classDiagram
    class CLI {
        +click.Group cli
        +init_cmd()
        +run_cmd()
        +status_cmd()
    }

    class Config {
        +load_config(path)
    }

    class LoggingSetup {
        +setup_logging(level, log_file)
    }

    class DBEngine {
        +build_engine(cfg)
    }

    class REDCapClient {
        -_project: Project
        +get_project_info()
        +get_metadata()
        +get_instruments()
        +get_events()
        +get_records(date_range_begin, forms)
    }

    class MigrationRunner {
        -cfg: dict
        -engine: Engine
        -schema_mgr: SchemaManager
        -tracker: IncrementalTracker
        -transformer: DataTransformer
        +run_all()
        +run_project(project_cfg)
        -_sync_project_info()
        -_sync_instruments()
        -_sync_events()
        -_snapshot_metadata()
        -_bulk_upsert()
    }

    class SchemaManager {
        -engine: Engine
        -db_schema: str
        +ensure_system_tables()
        +sync_table(table_def)
        +generate_views(table_defs)
        -_create_data_table()
        -_add_missing_columns()
        -_create_view()
    }

    class MetadataAnalyzer {
        -project_name: str
        +analyze(metadata)
        -_resolve_columns()
        -_checkbox_columns()
    }

    class DataTransformer {
        +transform_rows(rows, table_columns, run_id, migrated_at)
        -_coerce(value, sql_type, col_name)
        -_to_bool()
        -_to_date()
        -_to_datetime()
    }

    class IncrementalTracker {
        -engine: Engine
        -schema: str
        +get_last_run_time(project, form)
        +record_checkpoint(run_id, project, form, rows_loaded)
        +start_run(run_id, project, started_at)
        +finish_run(run_id, status, exported, loaded, error)
    }

    class REDCapProject {
        +url: str
        +token: str
        +name: str
    }

    class TableDef {
        +table_name: str
        +source_form: str
        +project_name: str
        +columns: list[ColumnDef]
    }

    class ColumnDef {
        +name: str
        +sql_type: str
        +nullable: bool
        +comment: str
    }

    CLI --> Config : loads
    CLI --> LoggingSetup : configures
    CLI --> DBEngine : builds
    CLI --> MigrationRunner : orchestrates

    MigrationRunner --> REDCapClient : fetches data
    MigrationRunner --> SchemaManager : manages schema
    MigrationRunner --> IncrementalTracker : tracks progress
    MigrationRunner --> DataTransformer : transforms data
    MigrationRunner --> MetadataAnalyzer : analyzes metadata

    SchemaManager --> TableDef : creates tables from
    MetadataAnalyzer --> TableDef : produces
    MetadataAnalyzer --> ColumnDef : produces

    REDCapClient --> REDCapProject : configured with
```

### Class Relationships Explanation

- **CLI** depends on **Config**, **LoggingSetup**, and **DBEngine** for initialization
- **MigrationRunner** is the central orchestrator, coordinating all other components
- **SchemaManager** and **MetadataAnalyzer** work together to create database schema from REDCap metadata
- **DataTransformer** converts raw REDCap data into database-ready format
- **IncrementalTracker** provides checkpointing for resumable migrations
- **REDCapClient** encapsulates all API interactions with REDCap

## 3. Workflow of Each Subcommand

### Init Command Workflow

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant SchemaManager
    participant DB

    User->>CLI: redcap-migrator init
    CLI->>SchemaManager: ensure_system_tables()
    SchemaManager->>DB: CREATE SCHEMA IF NOT EXISTS
    SchemaManager->>DB: CREATE TABLE migration_runs
    SchemaManager->>DB: CREATE TABLE migration_checkpoints
    SchemaManager->>DB: CREATE TABLE redcap_projects
    SchemaManager->>DB: CREATE TABLE redcap_instruments
    SchemaManager->>DB: CREATE TABLE redcap_events
    SchemaManager->>DB: CREATE TABLE redcap_metadata_log
    DB-->>SchemaManager: Tables created
    SchemaManager-->>CLI: Success
    CLI-->>User: System tables created successfully
```

### Run Command Workflow (Single Project)

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant MigrationRunner
    participant IncrementalTracker
    participant REDCapClient
    participant MetadataAnalyzer
    participant SchemaManager
    participant DataTransformer
    participant DB

    User->>CLI: redcap-migrator run --project study1
    CLI->>MigrationRunner: run_project(project_cfg)

    MigrationRunner->>IncrementalTracker: start_run(run_id, project, started_at)
    IncrementalTracker->>DB: INSERT migration_runs

    MigrationRunner->>REDCapClient: get_project_info()
    REDCapClient-->>MigrationRunner: project_info
    MigrationRunner->>DB: UPSERT redcap_projects

    MigrationRunner->>REDCapClient: get_instruments()
    REDCapClient-->>MigrationRunner: instruments
    MigrationRunner->>DB: SYNC redcap_instruments

    MigrationRunner->>REDCapClient: get_events()
    REDCapClient-->>MigrationRunner: events
    MigrationRunner->>DB: SYNC redcap_events

    MigrationRunner->>REDCapClient: get_metadata()
    REDCapClient-->>MigrationRunner: metadata
    MigrationRunner->>MetadataAnalyzer: analyze(metadata)
    MetadataAnalyzer-->>MigrationRunner: table_defs

    MigrationRunner->>DB: SNAPSHOT metadata_log

    loop For each table_def
        MigrationRunner->>SchemaManager: sync_table(table_def)
        SchemaManager->>DB: CREATE/ALTER TABLE
    end

    loop For each form
        MigrationRunner->>IncrementalTracker: get_last_run_time(project, form)
        IncrementalTracker->>DB: SELECT checkpoint
        IncrementalTracker-->>MigrationRunner: since_date

        MigrationRunner->>REDCapClient: get_records(since_date, [form])
        REDCapClient-->>MigrationRunner: records

        MigrationRunner->>DataTransformer: transform_rows(records, columns, run_id, migrated_at)
        DataTransformer-->>MigrationRunner: transformed_rows

        MigrationRunner->>DB: bulk_upsert(table, rows)
        MigrationRunner->>IncrementalTracker: record_checkpoint(run_id, project, form, rows_loaded)
        IncrementalTracker->>DB: INSERT checkpoint
    end

    MigrationRunner->>SchemaManager: generate_views(table_defs)
    SchemaManager->>DB: CREATE VIEW v_table

    MigrationRunner->>IncrementalTracker: finish_run(run_id, status, exported, loaded)
    IncrementalTracker->>DB: UPDATE migration_runs

    MigrationRunner-->>CLI: Success
    CLI-->>User: Migration complete
```

### Status Command Workflow

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant DB

    User->>CLI: redcap-migrator status --limit 10
    CLI->>DB: SELECT from migration_runs ORDER BY started_at DESC LIMIT 10
    DB-->>CLI: run_rows
    CLI->>User: Display formatted table
```

## 4. Error Handling Cases

### Configuration Errors
- **Missing config file**: CLI exits with error message
- **Invalid YAML**: yaml.safe_load raises exception, caught and logged
- **Missing environment variables**: Substitution leaves ${VAR} placeholders, may cause downstream errors

### Database Connection Errors
- **Invalid credentials**: SQLAlchemy engine creation fails, logged and re-raised
- **Network issues**: Connection pooling with pool_pre_ping handles stale connections
- **Schema creation failures**: Logged as warnings, migration continues where possible

### REDCap API Errors
- **Invalid token**: REDCap API returns error, logged in exception handler
- **Network timeouts**: Configurable timeout (default 120s), exceptions logged
- **Rate limiting**: Not explicitly handled, relies on REDCap's built-in limits
- **API changes**: Unexpected response format causes KeyError/TypeError, logged

### Schema Synchronization Errors
- **Column addition failures**: Logged as warnings, migration continues
- **View creation failures**: Logged as warnings, does not stop migration
- **Dialect-specific SQL issues**: Generic fallback upsert methods for Oracle/SQL Server

### Data Transformation Errors
- **Type coercion failures**: Falls back to string type, logged at debug level
- **Invalid date formats**: Returns None, logged at debug level
- **Checkbox parsing issues**: Creates fallback string column, logged

### Incremental Tracking Errors
- **Checkpoint read failures**: Returns None (full load), logged as warning
- **Checkpoint write failures**: Logged as error, does not stop migration

### Migration Run Errors
- **Any exception during run_project**: Caught, run marked as "failed", error_message stored
- **Partial failures**: Individual form failures logged, but run continues for other forms
- **Transaction rollbacks**: Explicit commits after each batch to avoid large rollbacks

### Logging and Monitoring
- All errors logged with appropriate levels (ERROR for failures, WARNING for non-critical issues)
- Migration run status tracks success/failure with error messages
- Debug logging for detailed troubleshooting of data issues

### Recovery Mechanisms
- **Incremental loads**: Failed runs can be retried without full reload
- **Idempotent operations**: Schema sync and data upserts are safe to re-run
- **Reference table sync**: Uses UPSERT operations, safe to re-run
- **Checkpoint-based resumption**: Tracks progress per form, allows partial recovery