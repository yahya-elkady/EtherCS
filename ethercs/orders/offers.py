"""Reads a seller's trade offer and trade from Steam and judges what they mean for the sale."""
import logging

from ethercs.steam.client import fetch_trade_info, fetch_trade_status

STEAM_ID64_BASE = 76561197960265728

# ETradeOfferState values
ACTIVE, ACCEPTED, IN_ESCROW = 2, 3, 11
DEAD_STATES = {4, 5, 6, 7, 8, 10}  # countered, expired, canceled, declined, invalid items

# ETradeStatus values. 12 is a reversal under Steam's trade protection.
COMPLETE = 3
REVERSED_STATES = {5, 6, 7, 11, 12}


def judge(offer, offer_id, buyer_steam_id, assetid):
    """
    'accepted', 'sent', 'dead' or 'waiting' for the offer of this sale;
    'mismatch' if it is some other offer.
    """
    given = (offer or {}).get("items_to_give") or []
    is_this_sale = (
        bool(offer)
        and str(offer.get("tradeofferid")) == str(offer_id)
        and offer.get("is_our_offer") is True
        and offer.get("accountid_other") == int(buyer_steam_id) - STEAM_ID64_BASE
        and len(given) == 1
        and str(given[0].get("assetid")) == str(assetid)
        and str(given[0].get("appid")) == "730"
        and not offer.get("items_to_receive")
    )
    if not is_this_sale:
        logging.warning("Trade offer %s does not match its sale", offer_id)
        return "mismatch"

    state = offer.get("trade_offer_state")
    if state == ACCEPTED:
        return "accepted"
    if state in DEAD_STATES:
        return "dead"
    return "sent" if state in (ACTIVE, IN_ESCROW) else "waiting"


def read_offer(api_key, offer_id, buyer_steam_id, assetid):
    """(verdict, trade id). The verdict is as judge(), or 'unknown' when Steam did not answer."""
    response = fetch_trade_info(api_key, str(offer_id))
    if response is None:
        return "unknown", None
    offer = (response.get("response") or {}).get("offer")
    verdict = judge(offer, offer_id, buyer_steam_id, assetid)
    trade_id = str(offer.get("tradeid") or "") if verdict == "accepted" else ""
    return verdict, trade_id or None


def read_trade(api_key, trade_id, buyer_steam_id, assetid):
    """
    (verdict, the item's new asset id). The verdict is 'complete', 'reversed', or 'unknown' when
    Steam did not answer or says something that settles nothing.
    """
    response = fetch_trade_status(api_key, trade_id)
    trades = ((response or {}).get("response") or {}).get("trades") or []
    trade = next((t for t in trades if str(t.get("tradeid")) == str(trade_id)), None)
    if not trade or str(trade.get("steamid_other")) != str(buyer_steam_id):
        return "unknown", None
    item = next((a for a in trade.get("assets_given") or [] if str(a.get("assetid")) == str(assetid)), None)
    if not item:
        return "unknown", None

    new_assetid = str(item.get("new_assetid") or "") or None
    if trade.get("status") in REVERSED_STATES:
        return "reversed", new_assetid
    return ("complete" if trade.get("status") == COMPLETE else "unknown"), new_assetid
