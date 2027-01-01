"""Command line tasks: `flask catalog import`, `flask seed`, `flask worker`."""
import click
from flask import current_app
from flask.cli import AppGroup, with_appcontext

catalog = AppGroup("catalog", help="The item catalogue.")


@catalog.command("import")
@click.option("--file", "path", type=click.Path(exists=True, dir_okay=False),
              help="Read a local all.json instead of downloading it.")
def import_catalog(path):
    """Add items missing from the assets table."""
    from ethercs.catalog.importer import import_items, read_source
    click.echo(f"Added {import_items(read_source(path))} items")


@click.command("seed")
@with_appcontext
def seed_command():
    """Add sample items and listings (development only)."""
    if current_app.config["APP_ENV"] not in ("development", "test"):
        raise click.ClickException("Sample data is only for development")
    from ethercs.catalog.sample import seed
    click.echo(f"Added {seed()} sample listings")


@click.command("worker")
@click.option("--once", is_flag=True, help="Run the jobs one time and exit.")
@with_appcontext
def worker_command(once):
    """Run the timed background jobs."""
    from ethercs import worker
    if once:
        worker.run_once()
    else:
        worker.run_forever(current_app.config["WORKER_INTERVAL_SECONDS"])


def register_commands(app):
    for command in (catalog, seed_command, worker_command):
        app.cli.add_command(command)
