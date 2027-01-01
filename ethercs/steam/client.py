"""
Calls to Steam. Inventories are read page by page and cached. When Steam rate limits us,
every call stops for a while instead of making it worse.
"""
import json
import logging
import time

import requests
from flask import current_app

from ethercs.cache import cache

INVENTORY_PAGE_SIZE = 2000
MAX_INVENTORY_PAGES = 20
ATTEMPTS = 3
COOLDOWN_SECONDS = 60
MAX_COOLDOWN_SECONDS = 900


def _back_off(response):
    """Pauses all Steam calls, longer each time Steam limits us again."""
    strikes = cache().count("steam:strikes", MAX_COOLDOWN_SECONDS)
    seconds = min(COOLDOWN_SECONDS * 2 ** (strikes - 1), MAX_COOLDOWN_SECONDS)
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        seconds = max(seconds, int(retry_after))
    cache().set("steam:cooldown", "1", seconds)
    logging.warning("Steam rate limit, pausing Steam calls for %s seconds", seconds)


def _get_json(url, params):
    if cache().get("steam:cooldown"):
        return None

    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = requests.get(url, params=params, timeout=10)
            if response.status_code == 429:
                _back_off(response)
                return None
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            # The error text includes the URL, which may carry an API key
            logging.error("Steam request failed: %s, attempt %s", type(e).__name__, attempt)
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status and 400 <= status < 500:
                return None # asking again will not help, e.g. a private inventory
            if attempt < ATTEMPTS:
                time.sleep(2 ** (attempt - 1))
    return None


def fetch_steam_info(steam_id):
    return _get_json("https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/",
                     {"key": current_app.config["STEAM_API_KEY"], "steamids": steam_id})


def fetch_trade_info(api_key, trade_offer_id):
    return _get_json("https://api.steampowered.com/IEconService/GetTradeOffer/v1/",
                     {"key": api_key, "tradeofferid": trade_offer_id})


def fetch_trade_status(api_key, trade_id):
    """The trade behind an accepted offer. Unlike the offer, it shows when Steam reverses it."""
    return _get_json("https://api.steampowered.com/IEconService/GetTradeStatus/v1/",
                     {"key": api_key, "tradeid": trade_id})


def fetch_inventory(steam_id):
    """The whole CS2 inventory as {'assets', 'descriptions', 'asset_properties'}, or None on failure."""
    key = f"inventory:{steam_id}"
    cached = cache().get(key)
    if cached:
        return json.loads(cached)

    url = f"https://steamcommunity.com/inventory/{steam_id}/730/2"
    params = {"l": "english", "count": INVENTORY_PAGE_SIZE}
    assets, descriptions, properties = [], [], []

    for _ in range(MAX_INVENTORY_PAGES):
        page = _get_json(url, dict(params))
        if page is None:
            return None # a partial inventory would look like missing items
        assets += page.get("assets", [])
        descriptions += page.get("descriptions", [])
        properties += page.get("asset_properties", [])
        if not page.get("more_items"):
            break
        params["start_assetid"] = page["last_assetid"]

    inventory = {"assets": assets, "descriptions": descriptions, "asset_properties": properties}
    cache().set(key, json.dumps(inventory), current_app.config["INVENTORY_CACHE_SECONDS"])
    logging.info("Inventory fetched for SteamID %s", steam_id)
    return inventory
