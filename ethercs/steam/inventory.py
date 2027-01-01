import re
from urllib.parse import parse_qs, urlparse

from ethercs.steam.items import PROPERTY_CERTIFICATE, item_details, property_values


def validate_trade_url(trade_url, steam_id):
    """
    Verify the trade URL belongs to the user's SteamID64.
    Returns (is_valid, token)
    """
    pattern = r"https://steamcommunity\.com/tradeoffer/new/\?partner=(\d+)&token=([a-zA-Z0-9_-]+)"
    match = re.fullmatch(pattern, trade_url)
    
    if not match:
        return False, None
    
    partner_id, token = match.groups()
    
    # Verify partner_id matches the user's SteamID32
    expected_partner_id = str(int(steam_id) - 76561197960265728)
    
    return partner_id == expected_partner_id, token

def parse_trade_link(trade_link):

    query = urlparse(trade_link).query
    params = parse_qs(query)
    
    partner = params.get('partner', [None])[0]
    token = params.get('token', [None])[0]

    return partner, token

def steam_link(description, steam_id=None, assetid=None, properties=None):
    """The item's inspect link with its blanks filled in, only if it opens Steam."""
    actions = description.get("actions")
    link = actions[0].get("link") if actions else None
    if not link or not link.startswith("steam://"):
        return None
    certificate = property_values(properties).get(PROPERTY_CERTIFICATE)
    for blank, value in (("%owner_steamid%", steam_id), ("%assetid%", assetid), ("%propid:6%", certificate)):
        if value:
            link = link.replace(blank, str(value))
    # A link with a blank left in it does not work
    return None if re.search(r"%(owner_steamid|assetid|propid:\d+)%", link) else link

def parse_and_sort_inventory(raw_inventory, steam_id=None):
    if not raw_inventory:
        return None

    assets = raw_inventory.get('assets', [])
    descriptions = raw_inventory.get('descriptions', [])

    if not assets:
        return None
        
    desc_lookup = {
        (desc['classid'], desc['instanceid']): desc
        for desc in descriptions
    }

    properties = {str(p.get("assetid")): p.get("asset_properties")
                  for p in raw_inventory.get("asset_properties") or []}

    inventory = []
    for asset in assets:
        key = (asset['classid'], asset['instanceid'])
        description = desc_lookup.get(key)

        if not description:
            continue

        inventory.append({
            'name': description.get('name'),
            'market_name': description.get('market_hash_name'),
            'tradable': description.get('tradable'),
            'inspect_link': steam_link(description, steam_id, asset['assetid'], properties.get(asset['assetid'])),
            'details': item_details(description, properties.get(asset['assetid'])),
            'icon_url': f"https://community.cloudflare.steamstatic.com/economy/image/{description.get('icon_url')}",
            
            'assetid': asset['assetid']
        })

    
    return inventory
