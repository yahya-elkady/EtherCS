"""Every staff action is recorded. Rows are only ever added."""
from ethercs.models import AdminLog, db


def log_action(actor_id, action, target, detail=""):
    db.session.add(AdminLog(actor_id=actor_id, action=action, target=target, detail=detail[:500]))
