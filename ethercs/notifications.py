"""Messages to users. Callers commit them together with whatever they are about."""
from ethercs.models import Notification, db


def notify(user_id, message, link=None):
    db.session.add(Notification(user_id=user_id, message=message, link=link))
