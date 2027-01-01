import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Enum, event
from sqlalchemy.dialects.mysql import BIGINT

db = SQLAlchemy()

def utcnow():
    return datetime.datetime.now(datetime.UTC)

def naive_now():
    """UTC without a time zone, the way DateTime columns come back from the database."""
    return utcnow().replace(tzinfo=None)

class User(db.Model):
    __tablename__ = "users"
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    steam_id = db.Column(BIGINT(unsigned=True), unique=True, index=True, nullable=False)

    display_name = db.Column(db.String(32), nullable=False)
    avatar = db.Column(db.Text, nullable=False)
    profile_url = db.Column(db.Text, nullable=False)

    trade_link = db.Column(db.LargeBinary, nullable=True) # Encrypted
    steam_api_key = db.Column(db.LargeBinary, nullable=True) # Encrypted
    wallet_address = db.Column(db.Text, nullable=True)
    wallet_changed_at = db.Column(db.DateTime, nullable=True)  # a new wallet is not paid at once

    email = db.Column(db.String(254), nullable=True)
    email_confirmed = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    discord_webhook = db.Column(db.LargeBinary, nullable=True)  # Encrypted

    role = db.Column(db.String(16), nullable=True)  # 'support' or 'admin'
    banned = db.Column(db.Boolean, nullable=False, default=False, server_default="0")  # from selling
    strikes_cleared_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    last_login = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

class Listing(db.Model):
    __tablename__ = "listings"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    seller_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    asset_id = db.Column(db.Integer, db.ForeignKey('assets.id'), nullable=False)

    assetid = db.Column(BIGINT(unsigned=True), nullable=False)

    price = db.Column(db.Numeric(10, 2), nullable=False)
    icon_url = db.Column(db.Text, nullable=False)
    inspect_link = db.Column(db.Text, nullable=True)

    # This copy of the item, read from Steam when it was listed
    float_value = db.Column(db.Double, nullable=True, index=True)
    paint_seed = db.Column(db.Integer, nullable=True, index=True)
    paint_index = db.Column(db.Integer, nullable=True)
    phase = db.Column(db.String(16), nullable=True)
    wear = db.Column(db.String(2), nullable=True)
    stattrak = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    souvenir = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    stickers = db.Column(db.JSON, nullable=True)  # [{name, id, slot, wear}]
    charms = db.Column(db.JSON, nullable=True)

    # Set while the listing is an auction; price is then the starting bid
    auction_ends_at = db.Column(db.DateTime, nullable=True, index=True)

    status = db.Column(Enum(
        'Active', 'Inactive', 'Locked',
        'Sold', 'Removed', name='status'),
        default='Active', nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    asset = db.relationship('Asset', backref='listings')

class Asset(db.Model):
    __tablename__ = "assets"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(255), unique=True, index=True, nullable=False)
    type = db.Column(Enum
        ('Skin', 'Case', 'Sticker', 'Agent', 'Music Kit', 'Tool', 'Patch', 'Graffiti', 'Pass',
         'Collectible', 'Charm', 'Gift', 'Key', 'Highlight', name='type'),
        nullable=False)
    category = db.Column(Enum
        ('Normal', 'Souvenir', 'StatTrak', 'Star','StarStatTrak', name='category'),
        default='Normal', nullable=False)

    quality = db.Column(db.String(32), nullable=True)
    color = db.Column(db.String(8), nullable = True)
    weapon_type = db.Column(db.String(64), nullable=True)
    skin = db.Column(db.String(64), nullable=True)
    exterior = db.Column(
        Enum('Factory New', 'Minimal Wear', 'Field-Tested', 'Well-Worn',
             'Battle-Scarred', 'Not Painted', name='exterior'),
        nullable=True)
    collection = db.Column(db.String(128), default=None, nullable=True)
    team = db.Column(
        Enum('Counter-Terrorist', 'Terrorist', 'Both Teams', name='team'),
        default=None, nullable=True)
    
    min_float = db.Column(db.Numeric(3,2), nullable=True)
    max_float = db.Column(db.Numeric(3,2), nullable=True)

    sticker_capsule = db.Column(db.String(128), nullable=True)
    sticker_effect = db.Column(db.String(16), nullable=True, default=None)
    sticker_type = db.Column(db.String(64), nullable=True)
    sticker_event = db.Column(db.String(64), nullable=True)
    sticker_team = db.Column(db.String(64), nullable=True)
    sticker_player = db.Column(db.String(64), nullable=True)

    icon_url = db.Column(db.String(512), nullable=False)

class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    buyer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id'), nullable=False)

    amount = db.Column(db.Numeric(10, 2), nullable=False)
    payment_reference = db.Column(db.String(66), nullable=False)
    fee_bps = db.Column(db.Integer, nullable=False, default=0, server_default="0")  # fixed at funding

    # Changed only by ethercs/orders/machine.py
    status = db.Column(Enum(
        'AwaitingPayment', 'Funded', 'SellerAccepted', 'OfferSent', 'InProtection',
        'Released', 'Refunded', 'Expired', 'Frozen', name='order_status'),
        default='AwaitingPayment', nullable=False, index=True)
    trade_offer_id = db.Column(BIGINT(unsigned=True), unique=True, index=True, nullable=True)
    trade_id = db.Column(db.String(20), nullable=True)  # the trade an accepted offer became
    received_assetid = db.Column(BIGINT(unsigned=True), nullable=True)  # the item's id in the buyer's inventory
    item_seen_at = db.Column(db.DateTime, nullable=True)  # first time it was seen there

    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=naive_now, nullable=False)
    funded_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    frozen_at = db.Column(db.DateTime, nullable=True)

class OrderEvent(db.Model):
    """The history of an order. Rows are only ever added."""
    __tablename__ = "order_events"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.id'), nullable=False, index=True)
    from_status = db.Column(db.String(16), nullable=True)
    to_status = db.Column(db.String(16), nullable=False)
    actor = db.Column(db.String(16), nullable=False)
    note = db.Column(db.String(255), nullable=False, default="")
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

def _refuse_change(mapper, connection, target):
    raise ValueError(f"{target.__tablename__} is append-only")

event.listen(OrderEvent, "before_update", _refuse_change)
event.listen(OrderEvent, "before_delete", _refuse_change)

class Sale(db.Model):
    """A completed sale, for price history."""
    __tablename__ = "sales"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.id'), nullable=False, unique=True)
    asset_id = db.Column(db.Integer, db.ForeignKey('assets.id'), nullable=False, index=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    float_value = db.Column(db.Double, nullable=True)
    paint_seed = db.Column(db.Integer, nullable=True)
    sold_at = db.Column(db.DateTime, default=naive_now, nullable=False, index=True)

class ListingSignature(db.Model):
    """The seller's signed terms for an on-chain sale. Stale once the price or wallet changes."""
    __tablename__ = "listing_signatures"

    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id'), primary_key=True, autoincrement=False)
    wallet = db.Column(db.String(42), nullable=False)
    asset_id = db.Column(db.BigInteger, nullable=False)  # the Steam assetid
    price_units = db.Column(db.BigInteger, nullable=False)  # USDC with 6 decimals
    fee_bps = db.Column(db.Integer, nullable=False)
    expiry = db.Column(db.BigInteger, nullable=False)
    nonce = db.Column(db.String(66), nullable=False)
    signature = db.Column(db.Text, nullable=False)

class ChainPayment(db.Model):
    """The terms of one on-chain order, and the buyer's authorisation once signed."""
    __tablename__ = "chain_payments"

    reference = db.Column(db.String(66), primary_key=True)  # the order ID on chain
    buyer_wallet = db.Column(db.String(42), nullable=False)
    seller_wallet = db.Column(db.String(42), nullable=False)
    asset_id = db.Column(db.BigInteger, nullable=False)
    price_units = db.Column(db.BigInteger, nullable=False)
    fee_bps = db.Column(db.Integer, nullable=False)
    expiry = db.Column(db.BigInteger, nullable=False)
    listing_nonce = db.Column(db.String(66), nullable=False)
    seller_signature = db.Column(db.Text, nullable=False)
    valid_before = db.Column(db.BigInteger, nullable=False)
    usdc_auth = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

    def listing_terms(self):
        """The contract's Listing struct."""
        return (self.seller_wallet, self.asset_id, self.price_units, self.fee_bps, self.expiry,
                bytes.fromhex(self.listing_nonce[2:]))

class Flag(db.Model):
    """A switch the system sets and a person clears."""
    __tablename__ = "flags"

    name = db.Column(db.String(40), primary_key=True)
    detail = db.Column(db.String(500), nullable=False, default="")
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class Case(db.Model):
    """A dispute or a frozen order waiting for a person."""
    __tablename__ = "cases"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.id'), nullable=False, index=True)
    opened_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # None: the system
    reason = db.Column(db.String(500), nullable=False)
    evidence = db.Column(db.JSON, nullable=False)
    status = db.Column(Enum('open', 'decided', name='case_status'), default='open', nullable=False, index=True)
    due_at = db.Column(db.DateTime, nullable=False)
    decision = db.Column(db.String(16), nullable=True)
    decision_reason = db.Column(db.String(500), nullable=True)
    decided_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class CaseNote(db.Model):
    __tablename__ = "case_notes"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    case_id = db.Column(db.Integer, db.ForeignKey('cases.id'), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    text = db.Column(db.String(2000), nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class AdminLog(db.Model):
    """What staff did. Rows are only ever added."""
    __tablename__ = "admin_log"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    action = db.Column(db.String(32), nullable=False)
    target = db.Column(db.String(64), nullable=False)
    detail = db.Column(db.String(500), nullable=False, default="")
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

event.listen(AdminLog, "before_update", _refuse_change)
event.listen(AdminLog, "before_delete", _refuse_change)

class Bargain(db.Model):
    """A price offer. No money is held until the seller accepts."""
    __tablename__ = "bargains"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id'), nullable=False, index=True)
    buyer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(Enum('open', 'accepted', 'declined', 'withdrawn', 'expired', name='bargain_status'),
                       default='open', nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class BuyOrder(db.Model):
    __tablename__ = "buy_orders"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    asset_id = db.Column(db.Integer, db.ForeignKey('assets.id'), nullable=False, index=True)
    max_price = db.Column(db.Numeric(10, 2), nullable=False)
    float_min = db.Column(db.Double, nullable=True)
    float_max = db.Column(db.Double, nullable=True)
    status = db.Column(Enum('active', 'filled', 'paused', 'cancelled', name='buy_order_status'),
                       default='active', nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class Bid(db.Model):
    __tablename__ = "bids"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id'), nullable=False, index=True)
    bidder_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    payment_reference = db.Column(db.String(66), nullable=False)  # held while leading
    state = db.Column(Enum('leading', 'refunded', 'won', name='bid_state'), default='leading', nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class SavedSearch(db.Model):
    __tablename__ = "saved_searches"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    name = db.Column(db.String(60), nullable=False)
    query_string = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class ApiKey(db.Model):
    __tablename__ = "api_keys"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    key_hash = db.Column(db.String(64), nullable=False, unique=True)  # the key itself is not stored
    prefix = db.Column(db.String(8), nullable=False)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class Watch(db.Model):
    __tablename__ = "watches"
    __table_args__ = (db.UniqueConstraint("user_id", "asset_id"),)

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    asset_id = db.Column(db.Integer, db.ForeignKey('assets.id'), nullable=False, index=True)
    max_price = db.Column(db.Numeric(10, 2), nullable=True)
    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class Notification(db.Model):
    __tablename__ = "notifications"
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    link = db.Column(db.String(255), nullable=True)  # a page on this site
    sent_at = db.Column(db.DateTime, nullable=True)  # by email or Discord

    created_at = db.Column(db.DateTime, default=naive_now, nullable=False)

class UsedNonce(db.Model):
    """Steam login responses that have already been used."""
    __tablename__ = "used_nonces"

    digest = db.Column(db.String(64), primary_key=True)
    used_at = db.Column(db.DateTime, default=utcnow, nullable=False)

class SimulatedPayment(db.Model):
    """Stands in for the escrow contract until it exists."""
    __tablename__ = "simulated_payments"

    reference = db.Column(db.String(40), primary_key=True)
    buyer_id = db.Column(db.Integer, nullable=False)
    seller_id = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    state = db.Column(db.String(16), default="started", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
