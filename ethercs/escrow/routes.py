"""Wallet linking, the seller's listing signature, and the buyer's payment signature."""
import secrets
import time
from datetime import UTC
from decimal import Decimal

from flask import Blueprint, current_app, jsonify, request, session

from ethercs.auth.decorators import authorization_required
from ethercs.auth.queries import get_user_by_user_id
from ethercs.escrow import chain as c
from ethercs.escrow import wallets
from ethercs.escrow.payments import payments
from ethercs.listings.queries import get_listing_by_id
from ethercs.models import ChainPayment, ListingSignature, db, naive_now
from ethercs.notifications import notify
from ethercs.orders import machine as m
from ethercs.orders import service
from ethercs.steam.client import fetch_inventory

bp = Blueprint('escrow', __name__)

LISTING_LIFETIME = 30 * 24 * 3600


def refuse(message, status=409):
    return jsonify(success=False, message=message), status


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def units(amount):
    return int(amount * Decimal(10**6))  # USDC has 6 decimals


@bp.route("/api/wallet/challenge", methods=['POST'])
@authorization_required
def wallet_challenge():
    message = wallets.challenge(body().get("address"))
    if not message:
        return refuse("That is not a wallet address", 400)
    return jsonify(success=True, message_to_sign=message)


@bp.route("/api/wallet/link", methods=['POST'])
@authorization_required
def wallet_link():
    address = wallets.verify(body().get("signature"))
    if not address:
        return refuse("The signature does not match. Try connecting again", 400)
    user = get_user_by_user_id(session["user_id"])
    if user.wallet_address != address:
        user.wallet_address, user.wallet_changed_at = address, naive_now()
        notify(user.id, "Your payout wallet was changed. Payouts wait 72 hours. Not you? Open a case", "/settings")
        db.session.commit()
    return jsonify(success=True, address=address)


# The seller signs the terms once; without that a listing cannot be bought on chain

def signature_for(listing, seller):
    """The stored signature, if it still matches the listing and the seller's wallet."""
    signature = db.session.get(ListingSignature, listing.id)
    if (signature and signature.price_units == units(listing.price) and signature.wallet == seller.wallet_address
            and signature.fee_bps == current_app.config["FEE_BPS"] and signature.expiry > time.time() + 900):
        return signature
    return None


def _own_listing(listing_id):
    listing = get_listing_by_id(listing_id)
    if listing and listing.seller_id == session["user_id"] and listing.status == "Active":
        return listing
    return None


def _typed_listing(chain, terms):
    return c.listing_typed_data(chain.id, chain.escrow.address, terms["wallet"], terms["asset_id"],
                                terms["price_units"], terms["fee_bps"], terms["expiry"], terms["nonce"])


@bp.route("/api/listings/<int:listing_id>/sign-data")
@authorization_required
def listing_sign_data(listing_id):
    listing = _own_listing(listing_id)
    wallet = get_user_by_user_id(session["user_id"]).wallet_address
    if not payments.on_chain() or not listing:
        return refuse("That listing cannot be signed", 404)
    if not wallet:
        return refuse("Link your wallet in Settings first")
    terms = {"listing_id": listing.id, "wallet": wallet, "asset_id": listing.assetid,
             "price_units": units(listing.price), "fee_bps": current_app.config["FEE_BPS"],
             "expiry": int(time.time()) + LISTING_LIFETIME, "nonce": "0x" + secrets.token_hex(32)}
    session["listing_terms"] = terms
    return jsonify(success=True, typed_data=_typed_listing(c.Chain(), terms))


@bp.route("/api/listings/<int:listing_id>/signature", methods=['POST'])
@authorization_required
def save_listing_signature(listing_id):
    terms = session.get("listing_terms")
    if not terms or terms["listing_id"] != listing_id or not _own_listing(listing_id):
        return refuse("Start signing again")
    signature = body().get("signature")
    if c.signer_of(_typed_listing(c.Chain(), terms), signature) != terms["wallet"]:
        return refuse("Sign with the wallet linked to your account", 400)
    db.session.merge(ListingSignature(signature=signature, **terms))
    db.session.commit()
    session.pop("listing_terms")
    return jsonify(success=True)


# The buyer signs one USDC authorisation; the server submits it and pays the gas

def _payable_order(order_id):
    order = service.get_order(order_id)
    if (payments.on_chain() and order and order.buyer_id == session["user_id"]
            and order.status == m.AWAITING_PAYMENT):
        return order
    return None


def _valid_before(order):
    return int((order.created_at.replace(tzinfo=UTC) + service.PAYMENT_WINDOW).timestamp())


@bp.route("/api/orders/<int:order_id>/payment-data")
@authorization_required
def payment_data(order_id):
    order = _payable_order(order_id)
    if not order or not payments.available():
        return refuse("This order is not waiting for your payment")
    listing = get_listing_by_id(order.listing_id)
    seller, buyer = get_user_by_user_id(order.seller_id), get_user_by_user_id(order.buyer_id)
    signed = signature_for(listing, seller)
    if not buyer.wallet_address or not signed:
        return refuse("This order cannot be paid. Check your wallet is linked")

    # Do not take money for an item the seller no longer has
    inventory = fetch_inventory(str(seller.steam_id))
    if inventory is not None and not any(str(a.get("assetid")) == str(listing.assetid) for a in inventory["assets"]):
        service.abandon(order_id, "The seller no longer has the item")
        return refuse("The seller no longer has this item. Nothing was charged")

    payment = db.session.get(ChainPayment, order.payment_reference)
    if not payment:
        payment = ChainPayment(
            reference=order.payment_reference, buyer_wallet=buyer.wallet_address, seller_wallet=signed.wallet,
            asset_id=signed.asset_id, price_units=signed.price_units, fee_bps=signed.fee_bps,
            expiry=signed.expiry, listing_nonce=signed.nonce, seller_signature=signed.signature,
            valid_before=_valid_before(order))
        db.session.add(payment)
        db.session.commit()
    return jsonify(success=True, typed_data=_typed_payment(c.Chain(), payment))


def _typed_payment(chain, payment):
    listing_hash = chain.escrow.functions.hashListing(payment.listing_terms()).call()
    nonce = chain.escrow.functions.paymentNonce(bytes.fromhex(payment.reference[2:]), listing_hash).call()
    return c.payment_typed_data(chain, payment.buyer_wallet, payment.price_units, payment.valid_before,
                                "0x" + nonce.hex())


@bp.route("/api/orders/<int:order_id>/pay", methods=['POST'])
@authorization_required
def pay(order_id):
    order = _payable_order(order_id)
    payment = order and db.session.get(ChainPayment, order.payment_reference)
    if not payment:
        return refuse("This order is not waiting for your payment")
    signature = body().get("signature")
    if c.signer_of(_typed_payment(c.Chain(), payment), signature) != payment.buyer_wallet:
        return refuse("Sign with the wallet linked to your account", 400)

    # Kept first, so the payment still goes through if the buyer leaves now
    payment.usdc_auth = signature
    db.session.commit()
    if not payments.submit(payment.reference):
        return refuse("The payment could not be sent. Check your USDC balance and try again")
    service.check_payment(order_id)
    return jsonify(success=True, paid=service.get_order(order_id).status == m.FUNDED)
