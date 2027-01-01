from ethercs.models import Asset


def get_asset_data_by_name(market_name):
    asset = (Asset
             .query
             .filter_by(name=market_name)
             .first())
    return asset


def get_asset_data_by_id(asset_id):
    asset = (Asset
             .query
             .filter_by(id=asset_id)
             .first())
    return asset
