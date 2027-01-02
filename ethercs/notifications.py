"""
Messages to users: on the site at once, and by email and Discord from the worker.
Callers commit them together with whatever they are about.
"""
import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage

import requests
from flask import current_app

from ethercs.crypto import decrypt
from ethercs.models import Notification, User, db, naive_now

SEND_WINDOW = timedelta(hours=24)  # older messages are not worth sending late


def notify(user_id, message, link=None):
    db.session.add(Notification(user_id=user_id, message=message, link=link))


def send_email(address, subject, body):
    config = current_app.config
    if not config["SMTP_HOST"]:
        return False
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = config["MAIL_FROM"], address, subject
    mail.set_content(body)
    with smtplib.SMTP(config["SMTP_HOST"], config["SMTP_PORT"], timeout=15) as server:
        server.starttls()
        if config["SMTP_USER"]:
            server.login(config["SMTP_USER"], config["SMTP_PASSWORD"])
        server.send_message(mail)
    return True


def send_discord(webhook, text):
    # No redirects: the address was checked to be Discord's
    response = requests.post(webhook, json={"content": text, "allowed_mentions": {"parse": []}},
                             timeout=10, allow_redirects=False)
    return response.ok


def send_pending():
    """Sends each new notification once to the user's email and Discord, where they set them."""
    pending = (db.session.query(Notification, User)
               .join(User, User.id == Notification.user_id)
               .filter(Notification.sent_at.is_(None), Notification.created_at >= naive_now() - SEND_WINDOW)
               .order_by(Notification.id)
               .limit(200).all())
    for notification, user in pending:
        # Marked first: a message lost to an outage is still on the site, a repeated one is spam
        notification.sent_at = naive_now()
        db.session.commit()
        text = notification.message
        if notification.link:
            text += f"\n{current_app.config['BASE_URL']}{notification.link}"
        try:
            if user.email and user.email_confirmed:
                send_email(user.email, "EtherCS: " + notification.message[:70], text)
            if user.discord_webhook:
                send_discord(decrypt(user.discord_webhook), text)
        except (OSError, smtplib.SMTPException, requests.RequestException) as e:
            # The error can contain the webhook address
            logging.warning("Could not send notification %s: %s", notification.id, type(e).__name__)
