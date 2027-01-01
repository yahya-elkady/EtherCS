import datetime
import logging

from ethercs.models import User, db


def is_user(steam_id):
    user = (User
            .query
            .filter_by(steam_id=steam_id)
            .first())
    return bool(user)


def get_user_by_steam_id(steam_id):
    return (User
            .query
            .filter_by(steam_id=steam_id)
            .first())


def get_user_by_user_id(user_id):
    return (User
            .query
            .filter_by(id=user_id)
            .first())


def update_last_login(user_id):
    # Triggers SQLAlchemy's `onupdate` for `last_login` without modifying any actual field.
    # This relies on `onupdate=datetime.datetime.now()` in the model definition.
    (db.session
     .query(User)
     .filter_by(id=user_id)
     .update({}))
    db.session.commit()
    logging.info(f"UserID: {user_id} - Logged in at {datetime.datetime.now(datetime.UTC)}")


def create_user(steam_data):
    # Validates steam data and stores it in DB
    if not steam_data:
        return None
    steam_data = steam_data["response"]["players"][0]

    steam_id = steam_data["steamid"]

    new_user = User(
        steam_id = steam_id,
        display_name = steam_data["personaname"],
        avatar = steam_data["avatar"],
        profile_url = steam_data["profileurl"]
    )
    db.session.add(new_user)
    db.session.commit()
    logging.info(f"New user added - SteamID64: {steam_id}")
    return True


def update_user_settings(user_id, setting, value):
    user = (User
            .query
            .filter_by(id=user_id)
            .first())
    if not user:
        return False

    if setting not in {"trade_link", "steam_api_key", "wallet_address"}:
        return False

    setattr(user, setting, value)
    try:
        db.session.commit()
        logging.info(f"UserID: {user_id} - Updated {setting}")
        return True
    except Exception as e:
        db.session.rollback()
        logging.error(f"UserID: {user_id} - Failed to update {setting}: {e}")
        return False
