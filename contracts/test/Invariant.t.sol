// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {EtherCSEscrow} from "../src/EtherCSEscrow.sol";

/// Random orders taken through random moves, by the right and the wrong callers.
contract Handler is Base {
    bytes32[] public ids;

    constructor() {
        super.setUp();
    }

    function contracts() external view returns (address, address) {
        return (address(escrow), address(usdc));
    }

    function everyone() external view returns (uint256) {
        return
            usdc.balanceOf(buyer) + usdc.balanceOf(seller) + usdc.balanceOf(treasury) + usdc.balanceOf(address(escrow));
    }

    function openOrder(uint96 price) external {
        bytes32 id = keccak256(abi.encode(ids.length));
        fund(id, uint96(bound(price, 1, 1000e6)));
        ids.push(id);
    }

    function move(uint256 pick, uint8 what, bool flag) external {
        if (ids.length == 0) return;
        bytes32 id = ids[pick % ids.length];
        what = what % 9;
        if (what < 3) vm.prank(verifier);
        else if (what < 5) vm.prank(guardian);
        else if (what == 5) vm.prank(buyer);
        else if (what == 6) vm.prank(seller);

        if (what == 0) {
            escrow.markDelivered(id, "");
        } else if (what == 1) {
            escrow.release(id);
        } else if (what == 2) {
            escrow.refund(id, "");
        } else if (what == 3) {
            escrow.freeze(id);
        } else if (what == 4) {
            escrow.arbitrate(id, flag, "");
        } else if (what == 5) {
            escrow.claimRefund(id);
        } else if (what == 6) {
            escrow.claimRelease(id);
        } else if (what == 7) {
            escrow.endFreeze(id);
        } else {
            vm.prank(seller);
            escrow.claim();
        }
    }

    function block_or_unblock(uint8 who, bool value) external {
        address[3] memory accounts = [buyer, seller, treasury];
        usdc.setBlocked(accounts[who % 3], value);
    }

    function later(uint32 by) external {
        vm.warp(block.timestamp + bound(by, 1 hours, 10 days));
    }

    function count() external view returns (uint256) {
        return ids.length;
    }

    function openValue() external view returns (uint256 total) {
        for (uint256 i; i < ids.length; i++) {
            (, uint96 price,,, EtherCSEscrow.State state,,,) = escrow.orders(ids[i]);
            if (
                state == EtherCSEscrow.State.Funded || state == EtherCSEscrow.State.Delivered
                    || state == EtherCSEscrow.State.Frozen
            ) total += price;
        }
    }
}

contract InvariantTest is Base {
    Handler handler;

    function setUp() public override {
        handler = new Handler();
        bytes4[] memory selectors = new bytes4[](4);
        selectors[0] = Handler.openOrder.selector;
        selectors[1] = Handler.move.selector;
        selectors[2] = Handler.block_or_unblock.selector;
        selectors[3] = Handler.later.selector;
        targetSelector(FuzzSelector(address(handler), selectors));
        targetContract(address(handler));
    }

    /// Money in the contract is open orders plus unclaimed payouts, never less.
    function invariant_money_held_covers_what_is_owed() public view {
        (address held, address token) = handler.contracts();
        EtherCSEscrow e = EtherCSEscrow(held);
        assertEq(e.totalOpen(), handler.openValue());
        assertGe(MockBalance(token).balanceOf(held), e.totalOpen() + e.totalClaimable());
        assertEq(MockBalance(token).balanceOf(held), e.totalOpen() + e.totalClaimable());
    }

    /// Nothing ever leaves for anyone but the buyer, the seller and the fee address.
    function invariant_money_stays_among_the_parties() public view {
        assertEq(handler.everyone(), 1_000_000e6);
    }
}

interface MockBalance {
    function balanceOf(address) external view returns (uint256);
}
