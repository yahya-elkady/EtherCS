// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {SignatureChecker} from "@openzeppelin/contracts/utils/cryptography/SignatureChecker.sol";

import {EtherCSEscrow} from "../src/EtherCSEscrow.sol";
import {IEtherCSEscrow} from "../src/IEtherCSEscrow.sol";
import {IUSDC} from "../src/IUSDC.sol";

/// Stands in for native USDC: EIP-3009 receive, and Circle's ability to block an address.
contract MockUSDC is ERC20("USD Coin", "USDC") {
    mapping(address => bool) public blocked;
    mapping(address => mapping(bytes32 => bool)) public used;

    function decimals() public pure override returns (uint8) {
        return 6;
    }

    function mint(address to, uint256 amount) external {
        _mint(to, amount);
    }

    function setBlocked(address who, bool value) external {
        blocked[who] = value;
    }

    function authDigest(address from, address to, uint256 value, uint256 validAfter, uint256 validBefore, bytes32 nonce)
        public
        view
        returns (bytes32)
    {
        return
            keccak256(abi.encode("auth", block.chainid, address(this), from, to, value, validAfter, validBefore, nonce));
    }

    function receiveWithAuthorization(
        address from,
        address to,
        uint256 value,
        uint256 validAfter,
        uint256 validBefore,
        bytes32 nonce,
        bytes calldata signature
    ) external {
        require(msg.sender == to, "caller must be the payee");
        require(block.timestamp > validAfter && block.timestamp < validBefore, "not valid now");
        require(!used[from][nonce], "authorisation used");
        bytes32 digest = authDigest(from, to, value, validAfter, validBefore, nonce);
        require(SignatureChecker.isValidSignatureNow(from, digest, signature), "bad signature");
        used[from][nonce] = true;
        _transfer(from, to, value);
    }

    function _update(address from, address to, uint256 value) internal override {
        require(!blocked[from] && !blocked[to], "blocked");
        super._update(from, to, value);
    }
}

abstract contract Base is Test {
    MockUSDC usdc;
    EtherCSEscrow escrow;

    address guardian = makeAddr("guardian");
    address verifier = makeAddr("verifier");
    address treasury = makeAddr("treasury");
    address seller;
    uint256 sellerKey;
    address buyer;
    uint256 buyerKey;

    uint96 constant PRICE = 100e6;
    uint16 constant FEE = 150;

    function setUp() public virtual {
        vm.warp(1_000_000);
        (seller, sellerKey) = makeAddrAndKey("seller");
        (buyer, buyerKey) = makeAddrAndKey("buyer");
        usdc = new MockUSDC();
        escrow = new EtherCSEscrow(IUSDC(address(usdc)), guardian, verifier, treasury, FEE);
        usdc.mint(buyer, 1_000_000e6);
    }

    function listing(uint96 price, bytes32 nonce) internal view returns (IEtherCSEscrow.Listing memory) {
        return IEtherCSEscrow.Listing(seller, 42, price, FEE, uint64(block.timestamp + 1 days), nonce);
    }

    function sign(uint256 key, bytes32 digest) internal pure returns (bytes memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, digest);
        return abi.encodePacked(r, s, v);
    }

    function auth(bytes32 orderId, IEtherCSEscrow.Listing memory l) internal view returns (bytes memory) {
        bytes32 nonce = escrow.paymentNonce(orderId, escrow.hashListing(l));
        uint256 until = block.timestamp + 1 hours;
        bytes32 digest = usdc.authDigest(buyer, address(escrow), l.price, 0, until, nonce);
        return abi.encode(uint256(0), until, sign(buyerKey, digest));
    }

    function fund(bytes32 orderId, uint96 price) internal {
        IEtherCSEscrow.Listing memory l = listing(price, orderId);
        escrow.fund(orderId, l, sign(sellerKey, escrow.hashListing(l)), buyer, auth(orderId, l));
    }

    function stateOf(bytes32 orderId) internal view returns (EtherCSEscrow.State state) {
        (,,,, state,,,) = escrow.orders(orderId);
    }
}
