"""CLI entry point for redcap-migrate."""
from __future__ import annotations

import sys
from pathlib import Path

import click

from redcap_migrator.config import load_config
from redcap_migrator.db.engine import build_engine
from redcap_migrator.logging_setup import setup_logging
from redcap_migrator.migration.runner import MigrationRunner
from redcap_migrator.schema.schema_manager import SchemaManager


@click.group()
@click.option(
    "--config", "-c",
    default="config/config.yaml",
    show_default=True,
    help="Path to config.yaml",
)
@click.pass_context
def cli(ctx: click.Context, config: str) -> None:
    """REDCap → RDBMS migration tool."""
    cfg_path = Path(config)
    if not cfg_path.exists():
        click.echo(f"ERROR: config file not found: {cfg_path}", err=True)
        sys.exit(1)

    cfg = load_config(cfg_path)
    setup_logging(
        level=cfg["migration"].get("log_level", "INFO"),
        log_file=cfg["migration"].get("log_file"),
    )
    engine = build_engine(cfg["target_db"])

    ctx.ensure_object(dict)
    ctx.obj["cfg"]    = cfg
    ctx.obj["engine"] = engine


# ------------------------------------------------------------------
# Commands
# ------------------------------------------------------------------


@cli.command("init")
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show which system tables would be created without modifying the target database",
)
@click.pass_context
def init_cmd(ctx: click.Context, dry_run: bool) -> None:
    """Create system tables in the target database."""
    cfg    = ctx.obj["cfg"]
    engine = ctx.obj["engine"]
    schema_mgr = SchemaManager(engine, cfg["target_db"]["schema"])
    if dry_run:
        tables_to_create = schema_mgr.dry_run_ensure_system_tables()
        for table_desc in tables_to_create:
            click.echo(table_desc)
        click.echo("Dry run complete. No target changes applied.")
    else:
        schema_mgr.ensure_system_tables()
        click.echo("System tables created successfully.")


@cli.command("run")
@click.option(
    "--project",
    "-p",
    default=None,
    help="Run only this project name (default: all configured projects)",
)
@click.option(
    "--full",
    is_flag=True,
    default=False,
    help="Force a full reload, ignoring incremental checkpoints",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show which source data would be migrated and what would happen on the target without modifying the target database",
)
@click.pass_context
def run_cmd(
    ctx: click.Context,
    project: str | None,
    full: bool,
    dry_run: bool,
) -> None:
    """Run the migration (incremental by default)."""
    cfg    = ctx.obj["cfg"]
    engine = ctx.obj["engine"]

    if full:
        cfg["migration"]["incremental"] = False

    runner = MigrationRunner(cfg, engine, dry_run=dry_run)

    if project:
        projects = [
            p for p in cfg["redcap"]["projects"]
            if p["name"] == project
        ]
        if not projects:
            click.echo(f"ERROR: project '{project}' not found in config.", err=True)
            sys.exit(1)
        runner.run_project(projects[0])
    else:
        runner.run_all()

    click.echo(
        "Migration complete."
        if not dry_run
        else "Dry run complete. No target changes applied."
    )


@cli.command("status")
@click.option("--project", "-p", default=None, help="Filter by project name")
@click.option("--limit", "-n", default=10, show_default=True, help="Number of runs to show")
@click.pass_context
def status_cmd(
    ctx: click.Context,
    project: str | None,
    limit: int,
) -> None:
    """Show recent migration runs."""
    from sqlalchemy import text

    cfg    = ctx.obj["cfg"]
    engine = ctx.obj["engine"]
    schema = cfg["target_db"]["schema"]

    where = "WHERE project_name = :p" if project else ""
    sql   = text(f"""
        SELECT run_id, project_name, started_at, completed_at,
               status, rows_exported, rows_loaded, error_message
        FROM {schema}.migration_runs
        {where}
        ORDER BY started_at DESC
        LIMIT :limit
    """)

    with engine.connect() as conn:
        rows = conn.execute(
            sql, {"p": project, "limit": limit} if project else {"limit": limit}
        ).fetchall()

    if not rows:
        click.echo("No migration runs found.")
        return

    click.echo(
        f"\n{'RUN ID':<38} {'PROJECT':<20} {'STARTED':<20} "
        f"{'STATUS':<10} {'EXPORTED':>8} {'LOADED':>7}"
    )
    click.echo("-" * 110)
    for row in rows:
        click.echo(
            f"{row[0]:<38} {row[1]:<20} {str(row[2])[:19]:<20} "
            f"{row[4]:<10} {str(row[5] or 0):>8} {str(row[6] or 0):>7}"
        )
        if row[7]:
            click.echo(f"  ERROR: {row[7][:120]}")
    click.echo()


if __name__ == "__main__":
    cli()
