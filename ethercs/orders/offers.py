"""Reads a seller's trade offer from Steam and judges what it means for the sale."""
import logging

from ethercs.steam.client import fetch_trade_info

STEAM_ID64_BASE = 76561197960265728

# ETradeOfferState values
ACTIVE, ACCEPTED, IN_ESCROW = 2, 3, 11
DEAD_STATES = {4, 5, 6, 7, 8, 10}  # countered, expired, canceled, declined, invalid items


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
    """As judge(), or 'unknown' when Steam did not answer."""
    response = fetch_trade_info(api_key, str(offer_id))
    if response is None:
        return "unknown"
    offer = (response.get("response") or {}).get("offer")
    return judge(offer, offer_id, buyer_steam_id, assetid)
