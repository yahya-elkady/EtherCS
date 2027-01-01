"""On-site notifications. Wired up in plan Step 11."""
import logging

from ethercs.models import Notification, db


def create_notification(user_id, message):
    if not message:
        return False
    new_notification = Notification(
        user_id = user_id,
        message = message
    )
    db.session.add(new_notification)
    db.session.commit()
    logging.info(f"Notification sent to UserID: {user_id}")
    return True


def get_notifications(user_id):
    return (Notification
     .query
     .filter_by(user_id = user_id)
     .all())


def update_notification_as_read(notification_id):
    notification = (Notification
                    .query
                    .filter_by(id=notification_id)
                    .first())
    if not notification:
        return False
    notification.is_read = True
    db.session.commit()
    return True
