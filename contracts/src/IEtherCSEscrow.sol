// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IEtherCSEscrow {
    struct Listing {
        // signed by the seller (EIP-712)
        address seller;
        uint64 assetId;
        uint96 price; // USDC, 6 decimals
        uint16 feeBps;
        uint64 expiry;
        bytes32 nonce; // usable once, so no double sale
    }

    event Funded(bytes32 indexed orderId, address indexed buyer, address indexed seller, uint96 price);
    event Delivered(bytes32 indexed orderId, uint64 releaseAfter, bytes32 evidenceHash);
    event Released(bytes32 indexed orderId, uint96 toSeller, uint96 fee);
    event Refunded(bytes32 indexed orderId, bytes32 evidenceHash);
    event Frozen(bytes32 indexed orderId, uint64 until);

    function fund(
        bytes32 orderId,
        Listing calldata listing,
        bytes calldata sellerSig,
        address buyer,
        bytes calldata usdcAuth
    ) external;

    function markDelivered(bytes32 orderId, bytes32 evidenceHash) external; // verifier: starts 8-day clock
    function release(bytes32 orderId) external; // verifier: after the clock
    function refund(bytes32 orderId, bytes32 evidenceHash) external; // verifier: any time before release
    function freeze(bytes32 orderId) external; // guardian: 30 days at most

    function claimRefund(bytes32 orderId) external; // buyer: not delivered 72 h after paying
    function claimRelease(bytes32 orderId) external; // seller: 3 days after the clock ends
}
