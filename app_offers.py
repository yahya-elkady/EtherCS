import logging

STEAM_ID64_BASE = 76561197960265728

# ETradeOfferState values
ACCEPTED = 3
DEAD_STATES = {4, 5, 6, 7, 8, 10} # countered, expired, canceled, declined, invalid items


def offer_outcome(offer, offer_id, buyer_steam_id, assetid):
    """
    Decides what an offer, as returned by Steam to the seller, means for a sale.
    Returns 'Success', 'Failed' or None (leave the transaction as it is).
    """
    if not offer:
        return None

    given = offer.get("items_to_give") or []
    is_this_sale = (
        str(offer.get("tradeofferid")) == str(offer_id)
        and offer.get("is_our_offer") is True
        and offer.get("accountid_other") == int(buyer_steam_id) - STEAM_ID64_BASE
        and len(given) == 1
        and str(given[0].get("assetid")) == str(assetid)
        and str(given[0].get("appid")) == "730"
        and not offer.get("items_to_receive")
    )
    if not is_this_sale:
        logging.warning("Trade offer %s does not match its sale", offer_id)
        return None

    state = offer.get("trade_offer_state")
    if state == ACCEPTED:
        return "Success"
    if state in DEAD_STATES:
        return "Failed"
    return None
