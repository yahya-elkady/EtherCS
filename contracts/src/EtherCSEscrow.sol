// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Ownable, Ownable2Step} from "@openzeppelin/contracts/access/Ownable2Step.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {SignatureChecker} from "@openzeppelin/contracts/utils/cryptography/SignatureChecker.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

import {IEtherCSEscrow} from "./IEtherCSEscrow.sol";
import {IUSDC} from "./IUSDC.sol";

/// @title EtherCS escrow
/// @notice Holds USDC for one sale at a time. An order's money can only reach that order's buyer,
/// or its seller minus the fee fixed when it was funded. Not upgradeable.
/// @dev The owner is the guardian and arbiter and should be a 2-of-3 multisig. The verifier
/// reports what happened on Steam; the contract cannot see that for itself.
contract EtherCSEscrow is IEtherCSEscrow, Ownable2Step, Pausable, ReentrancyGuard, EIP712 {
    using SafeERC20 for IERC20;

    enum State {
        None,
        Funded,
        Delivered,
        Frozen,
        Released,
        Refunded
    }

    struct Order {
        address buyer;
        uint96 price;
        address seller;
        uint16 feeBps;
        State state;
        uint64 fundedAt;
        uint64 releaseAfter; // zero until delivery is verified
        uint64 frozenUntil;
    }

    uint16 public constant MAX_FEE_BPS = 500; // 5%
    uint64 public constant PROTECTION_PERIOD = 8 days;
    uint64 public constant DELIVERY_LIMIT = 72 hours;
    uint64 public constant CLAIM_GRACE = 3 days;
    uint64 public constant FREEZE_LIMIT = 30 days;

    bytes32 public constant LISTING_TYPEHASH =
        keccak256("Listing(address seller,uint64 assetId,uint96 price,uint16 feeBps,uint64 expiry,bytes32 nonce)");

    IUSDC public immutable usdc;

    address public verifier;
    address public feeRecipient;
    uint16 public feeBps; // the least a new order pays

    mapping(bytes32 orderId => Order) public orders;
    mapping(address seller => mapping(bytes32 nonce => bool)) public nonceUsed;
    mapping(address account => uint256) public claimable; // payouts that could not be sent

    uint256 public totalOpen; // held for orders not yet settled
    uint256 public totalClaimable;

    event VerifierChanged(address indexed verifier);
    event FeeChanged(uint16 feeBps, address indexed feeRecipient);
    event ListingCancelled(address indexed seller, bytes32 indexed nonce);
    event PayoutHeld(address indexed account, uint256 amount);
    event Claimed(address indexed account, uint256 amount);

    error ZeroAddress();
    error WrongState();
    error NotAllowed();
    error TooEarly();
    error BadListing();
    error BadSignature();
    error FeeOutOfRange();
    error NothingToClaim();

    constructor(IUSDC usdc_, address guardian, address verifier_, address feeRecipient_, uint16 feeBps_)
        Ownable(guardian)
        EIP712("EtherCSEscrow", "1")
    {
        if (address(usdc_) == address(0)) revert ZeroAddress();
        usdc = usdc_;
        _setVerifier(verifier_);
        _setFee(feeBps_, feeRecipient_);
    }

    modifier onlyVerifier() {
        if (msg.sender != verifier) revert NotAllowed();
        _;
    }

    // ---------------------------------------------------------------- paying

    /// @notice Anyone may submit this: the buyer's USDC authorisation names this order and listing.
    /// @param usdcAuth abi.encode(uint256 validAfter, uint256 validBefore, bytes signature)
    function fund(
        bytes32 orderId,
        Listing calldata listing,
        bytes calldata sellerSig,
        address buyer,
        bytes calldata usdcAuth
    ) external nonReentrant whenNotPaused {
        if (orders[orderId].state != State.None) revert WrongState();
        if (
            buyer == address(0) || listing.seller == address(0) || buyer == listing.seller || listing.price == 0
                || block.timestamp > listing.expiry || nonceUsed[listing.seller][listing.nonce]
        ) revert BadListing();
        if (listing.feeBps < feeBps || listing.feeBps > MAX_FEE_BPS) revert FeeOutOfRange();

        bytes32 listingHash = hashListing(listing);
        if (!SignatureChecker.isValidSignatureNow(listing.seller, listingHash, sellerSig)) revert BadSignature();

        nonceUsed[listing.seller][listing.nonce] = true;
        orders[orderId] = Order({
            buyer: buyer,
            price: listing.price,
            seller: listing.seller,
            feeBps: listing.feeBps,
            state: State.Funded,
            fundedAt: uint64(block.timestamp),
            releaseAfter: 0,
            frozenUntil: 0
        });
        totalOpen += listing.price;
        emit Funded(orderId, buyer, listing.seller, listing.price);

        _collect(buyer, listing.price, paymentNonce(orderId, listingHash), usdcAuth);
    }

    function _collect(address buyer, uint256 price, bytes32 nonce, bytes calldata usdcAuth) private {
        (uint256 validAfter, uint256 validBefore, bytes memory signature) =
            abi.decode(usdcAuth, (uint256, uint256, bytes));
        usdc.receiveWithAuthorization(buyer, address(this), price, validAfter, validBefore, nonce, signature);
    }

    /// @notice The seller withdraws a signed listing before anyone pays for it.
    function cancelListing(bytes32 nonce) external {
        nonceUsed[msg.sender][nonce] = true;
        emit ListingCancelled(msg.sender, nonce);
    }

    function hashListing(Listing calldata listing) public view returns (bytes32) {
        return _hashTypedDataV4(
            keccak256(
                abi.encode(
                    LISTING_TYPEHASH,
                    listing.seller,
                    listing.assetId,
                    listing.price,
                    listing.feeBps,
                    listing.expiry,
                    listing.nonce
                )
            )
        );
    }

    /// @notice The EIP-3009 nonce the buyer must sign, which ties the payment to one order.
    function paymentNonce(bytes32 orderId, bytes32 listingHash) public pure returns (bytes32) {
        return keccak256(abi.encode(orderId, listingHash));
    }

    // ---------------------------------------------------------------- verifier

    function markDelivered(bytes32 orderId, bytes32 evidenceHash) external onlyVerifier {
        Order storage order = _inState(orderId, State.Funded);
        order.state = State.Delivered;
        order.releaseAfter = uint64(block.timestamp) + PROTECTION_PERIOD;
        emit Delivered(orderId, order.releaseAfter, evidenceHash);
    }

    function release(bytes32 orderId) external nonReentrant onlyVerifier {
        Order storage order = _inState(orderId, State.Delivered);
        if (block.timestamp < order.releaseAfter) revert TooEarly();
        _payOutSeller(orderId, order);
    }

    function refund(bytes32 orderId, bytes32 evidenceHash) external nonReentrant onlyVerifier {
        Order storage order = orders[orderId];
        if (order.state != State.Funded && order.state != State.Delivered) revert WrongState();
        _payBackBuyer(orderId, order, evidenceHash);
    }

    // ---------------------------------------------------------------- guardian and arbiter

    /// @notice Stops an order for 30 days at most. An order can be frozen once.
    function freeze(bytes32 orderId) external onlyOwner {
        Order storage order = orders[orderId];
        if (order.state != State.Funded && order.state != State.Delivered) revert WrongState();
        order.state = State.Frozen;
        order.frozenUntil = uint64(block.timestamp) + FREEZE_LIMIT;
        emit Frozen(orderId, order.frozenUntil);
    }

    /// @notice Decides a frozen order. The only choices are its own buyer or its own seller.
    function arbitrate(bytes32 orderId, bool refundBuyer, bytes32 evidenceHash) external nonReentrant onlyOwner {
        Order storage order = _inState(orderId, State.Frozen);
        if (refundBuyer) _payBackBuyer(orderId, order, evidenceHash);
        else _payOutSeller(orderId, order);
    }

    /// @notice With no decision in time, anyone can finish the order: the seller if delivery had
    /// been verified, otherwise the buyer.
    function endFreeze(bytes32 orderId) external nonReentrant {
        Order storage order = _inState(orderId, State.Frozen);
        if (block.timestamp < order.frozenUntil) revert TooEarly();
        if (order.releaseAfter != 0) _payOutSeller(orderId, order);
        else _payBackBuyer(orderId, order, bytes32(0));
    }

    /// @notice Stops new orders only. Refunds and payouts are never paused.
    function pause() external onlyOwner {
        _pause();
    }

    function unpause() external onlyOwner {
        _unpause();
    }

    function setVerifier(address verifier_) external onlyOwner {
        _setVerifier(verifier_);
    }

    /// @notice Applies to orders funded from now on.
    function setFee(uint16 feeBps_, address feeRecipient_) external onlyOwner {
        _setFee(feeBps_, feeRecipient_);
    }

    // ---------------------------------------------------------------- the exits that need no one else

    function claimRefund(bytes32 orderId) external nonReentrant {
        Order storage order = _inState(orderId, State.Funded);
        if (msg.sender != order.buyer) revert NotAllowed();
        if (block.timestamp < order.fundedAt + DELIVERY_LIMIT) revert TooEarly();
        _payBackBuyer(orderId, order, bytes32(0));
    }

    function claimRelease(bytes32 orderId) external nonReentrant {
        Order storage order = _inState(orderId, State.Delivered);
        if (msg.sender != order.seller) revert NotAllowed();
        if (block.timestamp < order.releaseAfter + CLAIM_GRACE) revert TooEarly();
        _payOutSeller(orderId, order);
    }

    /// @notice Collects a payout that failed earlier. Only to the account it was meant for.
    function claim() external nonReentrant {
        uint256 amount = claimable[msg.sender];
        if (amount == 0) revert NothingToClaim();
        claimable[msg.sender] = 0;
        totalClaimable -= amount;
        emit Claimed(msg.sender, amount);
        IERC20(usdc).safeTransfer(msg.sender, amount);
    }

    // ---------------------------------------------------------------- inside

    function _inState(bytes32 orderId, State state) private view returns (Order storage order) {
        order = orders[orderId];
        if (order.state != state) revert WrongState();
    }

    function _payOutSeller(bytes32 orderId, Order storage order) private {
        uint96 fee = uint96(uint256(order.price) * order.feeBps / 10_000);
        uint96 toSeller = order.price - fee;
        order.state = State.Released;
        totalOpen -= order.price;
        emit Released(orderId, toSeller, fee);
        _pay(order.seller, toSeller);
        _pay(feeRecipient, fee);
    }

    function _payBackBuyer(bytes32 orderId, Order storage order, bytes32 evidenceHash) private {
        order.state = State.Refunded;
        totalOpen -= order.price;
        emit Refunded(orderId, evidenceHash);
        _pay(order.buyer, order.price);
    }

    /// @dev A blocked address must not stop anyone else's order, so a failed transfer is kept.
    function _pay(address to, uint256 amount) private {
        if (amount == 0) return;
        if (!IERC20(usdc).trySafeTransfer(to, amount)) {
            claimable[to] += amount;
            totalClaimable += amount;
            emit PayoutHeld(to, amount);
        }
    }

    function _setVerifier(address verifier_) private {
        if (verifier_ == address(0)) revert ZeroAddress();
        verifier = verifier_;
        emit VerifierChanged(verifier_);
    }

    function _setFee(uint16 feeBps_, address feeRecipient_) private {
        if (feeBps_ > MAX_FEE_BPS) revert FeeOutOfRange();
        if (feeRecipient_ == address(0)) revert ZeroAddress();
        feeBps = feeBps_;
        feeRecipient = feeRecipient_;
        emit FeeChanged(feeBps_, feeRecipient_);
    }
}
