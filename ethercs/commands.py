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


orders = AppGroup("orders", help="Look into and decide orders.")


@orders.command("history")
@click.argument("order_id", type=int)
def order_history(order_id):
    """Print everything that happened to an order."""
    from ethercs.models import OrderEvent
    for e in OrderEvent.query.filter_by(order_id=order_id).order_by(OrderEvent.id):
        click.echo(f"{e.created_at:%Y-%m-%d %H:%M}  {e.from_status or '-'} -> {e.to_status}  [{e.actor}] {e.note}")


@orders.command("freeze")
@click.argument("order_id", type=int)
@click.option("--reason", required=True)
def freeze_order(order_id, reason):
    """Stop an order while it is looked into."""
    from ethercs.orders import service
    if not service.get_order(order_id) or not service.freeze(order_id, reason):
        raise click.ClickException("That order cannot be frozen")


@orders.command("resolve")
@click.argument("order_id", type=int)
@click.argument("move", type=click.Choice(["release", "refund"]))
@click.option("--reason", required=True)
def resolve_order(order_id, move, reason):
    """Decide a frozen order: pay the seller or refund the buyer."""
    from ethercs.orders import service
    if not service.get_order(order_id) or not service.resolve(order_id, move, reason):
        raise click.ClickException("Only a frozen order can be decided")


@click.command("clear-mismatch")
@with_appcontext
def clear_mismatch_command():
    """Allow new orders again, after a person has found out why the chain check failed."""
    from ethercs.models import Flag, db
    flag = db.session.get(Flag, "chain_mismatch")
    if not flag:
        click.echo("Nothing to clear")
        return
    click.echo(flag.detail)
    db.session.delete(flag)
    db.session.commit()
    click.echo("Cleared")


@click.command("make-staff")
@click.argument("user_id", type=int)
@click.argument("role", type=click.Choice(["support", "admin", "none"]))
@with_appcontext
def make_staff_command(user_id, role):
    """Give or take away a staff role."""
    from ethercs.models import User, db
    user = db.session.get(User, user_id)
    if not user:
        raise click.ClickException("No such user")
    user.role = None if role == "none" else role
    db.session.commit()
    click.echo(f"User {user_id} is now {role}")


def register_commands(app):
    for command in (catalog, clear_mismatch_command, make_staff_command, orders, seed_command, worker_command):
        app.cli.add_command(command)
