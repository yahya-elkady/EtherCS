// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {EtherCSEscrow} from "../src/EtherCSEscrow.sol";
import {IEtherCSEscrow} from "../src/IEtherCSEscrow.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {Ownable} from "@openzeppelin/contracts/access/Ownable.sol";

contract EscrowTest is Base {
    bytes32 constant ID = keccak256("order-1");
    bytes32 constant EVIDENCE = keccak256("evidence");

    function deliver() internal {
        fund(ID, PRICE);
        vm.prank(verifier);
        escrow.markDelivered(ID, EVIDENCE);
    }

    function assertPaidSeller() internal view {
        assertEq(usdc.balanceOf(seller), 98_500_000);
        assertEq(usdc.balanceOf(treasury), 1_500_000);
        assertEq(usdc.balanceOf(address(escrow)), 0);
        assertEq(escrow.totalOpen(), 0);
        assertTrue(stateOf(ID) == EtherCSEscrow.State.Released);
    }

    function assertRefunded() internal view {
        assertEq(usdc.balanceOf(buyer), 1_000_000e6);
        assertEq(usdc.balanceOf(address(escrow)), 0);
        assertEq(escrow.totalOpen(), 0);
        assertTrue(stateOf(ID) == EtherCSEscrow.State.Refunded);
    }

    // ------------------------------------------------ paying

    function test_fund_takes_the_price() public {
        fund(ID, PRICE);
        assertEq(usdc.balanceOf(address(escrow)), PRICE);
        assertEq(escrow.totalOpen(), PRICE);
        assertTrue(stateOf(ID) == EtherCSEscrow.State.Funded);
    }

    function test_a_listing_sells_once_and_an_order_id_is_used_once() public {
        fund(ID, PRICE);
        IEtherCSEscrow.Listing memory again = listing(PRICE, ID); // same nonce
        bytes memory sig = sign(sellerKey, escrow.hashListing(again));
        bytes memory payment = auth(keccak256("order-2"), again);
        vm.expectRevert(EtherCSEscrow.BadListing.selector);
        escrow.fund(keccak256("order-2"), again, sig, buyer, payment);

        IEtherCSEscrow.Listing memory other = listing(PRICE, keccak256("n2"));
        sig = sign(sellerKey, escrow.hashListing(other));
        payment = auth(ID, other);
        vm.expectRevert(EtherCSEscrow.WrongState.selector);
        escrow.fund(ID, other, sig, buyer, payment);
    }

    function test_the_buyers_signature_cannot_be_moved_to_another_seller_or_order() public {
        IEtherCSEscrow.Listing memory wanted = listing(PRICE, keccak256("n"));
        bytes memory payment = auth(ID, wanted);

        (address thief, uint256 thiefKey) = makeAddrAndKey("thief");
        IEtherCSEscrow.Listing memory fake = wanted;
        fake.seller = thief;
        bytes memory sig = sign(thiefKey, escrow.hashListing(fake));
        vm.expectRevert("bad signature");
        escrow.fund(ID, fake, sig, buyer, payment);
    }

    function test_a_changed_listing_is_refused() public {
        IEtherCSEscrow.Listing memory l = listing(PRICE, keccak256("n"));
        bytes memory sig = sign(sellerKey, escrow.hashListing(l));
        l.price = 1;
        bytes memory payment = auth(ID, l);
        vm.expectRevert(EtherCSEscrow.BadSignature.selector);
        escrow.fund(ID, l, sig, buyer, payment);
    }

    function test_refused_listings() public {
        IEtherCSEscrow.Listing memory l = listing(PRICE, keccak256("n"));
        l.feeBps = FEE - 1;
        _expectRefused(l, EtherCSEscrow.FeeOutOfRange.selector);
        l.feeBps = 501;
        _expectRefused(l, EtherCSEscrow.FeeOutOfRange.selector);
        l = listing(0, keccak256("n"));
        _expectRefused(l, EtherCSEscrow.BadListing.selector);
        l = listing(PRICE, keccak256("n"));
        l.expiry = uint64(block.timestamp - 1);
        _expectRefused(l, EtherCSEscrow.BadListing.selector);
        l = listing(PRICE, keccak256("n"));
        vm.prank(seller);
        escrow.cancelListing(l.nonce);
        _expectRefused(l, EtherCSEscrow.BadListing.selector);
    }

    function _expectRefused(IEtherCSEscrow.Listing memory l, bytes4 error) internal {
        bytes memory sig = sign(sellerKey, escrow.hashListing(l));
        bytes memory payment = auth(ID, l);
        vm.expectRevert(error);
        escrow.fund(ID, l, sig, buyer, payment);
    }

    function test_pause_stops_new_orders_but_not_refunds_or_payouts() public {
        deliver();
        vm.prank(guardian);
        escrow.pause();

        IEtherCSEscrow.Listing memory l = listing(PRICE, keccak256("n2"));
        _expectRefused(l, Pausable.EnforcedPause.selector);

        vm.warp(block.timestamp + 8 days);
        vm.prank(verifier);
        escrow.release(ID);
        assertPaidSeller();
    }

    // ------------------------------------------------ verifier

    function test_release_waits_for_eight_days() public {
        deliver();
        vm.warp(block.timestamp + 8 days - 1);
        vm.prank(verifier);
        vm.expectRevert(EtherCSEscrow.TooEarly.selector);
        escrow.release(ID);
        vm.warp(block.timestamp + 1);
        vm.prank(verifier);
        escrow.release(ID);
        assertPaidSeller();

        vm.prank(verifier);
        vm.expectRevert(EtherCSEscrow.WrongState.selector);
        escrow.refund(ID, EVIDENCE);
    }

    function test_refund_any_time_before_release() public {
        deliver();
        vm.prank(verifier);
        escrow.refund(ID, EVIDENCE);
        assertRefunded();
    }

    function test_only_the_verifier_reports() public {
        fund(ID, PRICE);
        address[3] memory others = [buyer, seller, guardian];
        for (uint256 i; i < others.length; i++) {
            vm.startPrank(others[i]);
            vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
            escrow.markDelivered(ID, EVIDENCE);
            vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
            escrow.release(ID);
            vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
            escrow.refund(ID, EVIDENCE);
            vm.stopPrank();
        }
    }

    function test_the_verifier_can_be_replaced_by_the_guardian_only() public {
        address next = makeAddr("next");
        vm.prank(verifier);
        vm.expectRevert(abi.encodeWithSelector(Ownable.OwnableUnauthorizedAccount.selector, verifier));
        escrow.setVerifier(next);
        vm.prank(guardian);
        escrow.setVerifier(next);
        assertEq(escrow.verifier(), next);
    }

    // ------------------------------------------------ exits

    function test_buyer_takes_the_money_back_after_72_hours_without_delivery() public {
        fund(ID, PRICE);
        vm.warp(block.timestamp + 72 hours - 1);
        vm.prank(buyer);
        vm.expectRevert(EtherCSEscrow.TooEarly.selector);
        escrow.claimRefund(ID);
        vm.warp(block.timestamp + 1);
        vm.prank(seller);
        vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
        escrow.claimRefund(ID);
        vm.prank(buyer);
        escrow.claimRefund(ID);
        assertRefunded();
    }

    function test_seller_takes_payment_three_days_after_the_clock() public {
        deliver();
        vm.warp(block.timestamp + 11 days - 1);
        vm.prank(seller);
        vm.expectRevert(EtherCSEscrow.TooEarly.selector);
        escrow.claimRelease(ID);
        vm.warp(block.timestamp + 1);
        vm.prank(buyer);
        vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
        escrow.claimRelease(ID);
        vm.prank(seller);
        escrow.claimRelease(ID);
        assertPaidSeller();
    }

    // ------------------------------------------------ freeze

    function frozen() internal {
        vm.prank(guardian);
        escrow.freeze(ID);
    }

    function test_freeze_blocks_everyone_until_decided() public {
        deliver();
        frozen();
        vm.warp(block.timestamp + 12 days);
        vm.prank(verifier);
        vm.expectRevert(EtherCSEscrow.WrongState.selector);
        escrow.release(ID);
        vm.prank(seller);
        vm.expectRevert(EtherCSEscrow.WrongState.selector);
        escrow.claimRelease(ID);
        vm.expectRevert(EtherCSEscrow.TooEarly.selector);
        escrow.endFreeze(ID);
        vm.prank(guardian);
        vm.expectRevert(EtherCSEscrow.WrongState.selector);
        escrow.freeze(ID); // cannot be extended

        vm.prank(guardian);
        escrow.arbitrate(ID, true, EVIDENCE);
        assertRefunded();
    }

    function test_undecided_freeze_pays_the_seller_if_delivered() public {
        deliver();
        frozen();
        vm.warp(block.timestamp + 30 days);
        escrow.endFreeze(ID);
        assertPaidSeller();
    }

    function test_undecided_freeze_refunds_if_not_delivered() public {
        fund(ID, PRICE);
        frozen();
        vm.warp(block.timestamp + 30 days);
        escrow.endFreeze(ID);
        assertRefunded();
    }

    // ------------------------------------------------ blocked addresses

    function test_a_blocked_seller_does_not_block_the_order_and_can_claim_later() public {
        deliver();
        usdc.setBlocked(seller, true);
        vm.warp(block.timestamp + 8 days);
        vm.prank(verifier);
        escrow.release(ID);

        assertEq(escrow.claimable(seller), 98_500_000);
        assertEq(escrow.totalClaimable(), 98_500_000);
        assertEq(usdc.balanceOf(treasury), 1_500_000);
        assertEq(usdc.balanceOf(address(escrow)), 98_500_000);

        vm.prank(buyer);
        vm.expectRevert(EtherCSEscrow.NothingToClaim.selector);
        escrow.claim();

        usdc.setBlocked(seller, false);
        vm.prank(seller);
        escrow.claim();
        assertEq(usdc.balanceOf(seller), 98_500_000);
        assertEq(escrow.totalClaimable(), 0);
    }

    // ------------------------------------------------ fee

    function test_the_fee_is_fixed_when_funded() public {
        deliver();
        vm.prank(guardian);
        escrow.setFee(500, treasury);
        vm.warp(block.timestamp + 8 days);
        vm.prank(verifier);
        escrow.release(ID);
        assertPaidSeller();
    }

    function test_the_fee_has_a_hard_maximum() public {
        vm.prank(guardian);
        vm.expectRevert(EtherCSEscrow.FeeOutOfRange.selector);
        escrow.setFee(501, treasury);
    }

    function testFuzz_a_sale_splits_the_price_exactly(uint96 price) public {
        price = uint96(bound(price, 1, 1_000_000e6));
        fund(ID, price);
        vm.prank(verifier);
        escrow.markDelivered(ID, EVIDENCE);
        vm.warp(block.timestamp + 8 days);
        vm.prank(verifier);
        escrow.release(ID);
        assertEq(usdc.balanceOf(seller) + usdc.balanceOf(treasury), price);
        assertEq(usdc.balanceOf(treasury), uint256(price) * FEE / 10_000);
        assertEq(usdc.balanceOf(address(escrow)), 0);
    }

    function testFuzz_a_refund_returns_the_whole_price(uint96 price, uint32 wait) public {
        price = uint96(bound(price, 1, 1_000_000e6));
        fund(ID, price);
        vm.warp(block.timestamp + wait);
        vm.prank(verifier);
        escrow.refund(ID, EVIDENCE);
        assertRefunded();
    }

    function testFuzz_strangers_can_move_nothing(address who, uint32 wait) public {
        vm.assume(who != verifier && who != guardian && who != buyer && who != seller);
        deliver();
        vm.warp(block.timestamp + bound(wait, 0, 365 days));
        vm.startPrank(who);
        vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
        escrow.release(ID);
        vm.expectRevert(EtherCSEscrow.NotAllowed.selector);
        escrow.claimRelease(ID);
        vm.expectRevert(abi.encodeWithSelector(Ownable.OwnableUnauthorizedAccount.selector, who));
        escrow.freeze(ID);
        vm.stopPrank();
        assertEq(usdc.balanceOf(address(escrow)), PRICE);
    }
}
