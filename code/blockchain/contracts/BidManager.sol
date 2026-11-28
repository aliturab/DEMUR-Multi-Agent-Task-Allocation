// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./interfaces/IAgentRegistry.sol";
import "./interfaces/IBidManager.sol";
import "./interfaces/ITaskManager.sol";

contract BidManager is IBidManager {
    ITaskManager public immutable taskManager;
    IAgentRegistry public immutable agentRegistry;

    struct Bid {
        bool exists;
        uint192 expectedUtility;
    }

    mapping(uint256 taskId => mapping(address agent => Bid)) private _bids;

    event BidSubmitted(
        uint256 indexed taskId,
        address indexed agent,
        uint256 expectedUtility,
        bytes32 capabilityVectorHash,
        uint256 timestamp
    );

    error BidderNotRegistered();
    error TaskNotFound();
    error TaskNotOpenForBidding();
    error BiddingClosed();
    error NotEligibleForTask();
    error DuplicateBid();
    error InvalidBidSignature();
    error BidTimestampSkew();
    error NotAuthenticated();
    error ExpectedUtilityTooLarge();

    uint256 public constant MAX_BID_TIMESTAMP_DRIFT = 15 minutes;

    constructor(address taskManager_, address agentRegistry_) {
        taskManager = ITaskManager(taskManager_);
        agentRegistry = IAgentRegistry(agentRegistry_);
    }

    function getBidDigest(uint256 taskId, bytes32 capabilityVectorHash, uint256 expectedUtility, uint256 bidTimestamp)
        external
        view
        returns (bytes32 digest, bytes32 personalMessageHash)
    {
        _loadOpenTask(taskId);
        (digest, personalMessageHash) = _bidHashes(msg.sender, taskId, capabilityVectorHash, expectedUtility, bidTimestamp);
    }

    function submitBid(
        uint256 taskId,
        bytes32 capabilityVectorHash,
        uint256 expectedUtility,
        uint256 bidTimestamp,
        uint8 v,
        bytes32 r,
        bytes32 s
    ) external {
        (, bool biddingOpen, uint256 deadline, bytes32[] memory requiredTags) = taskManager.getTaskBiddingView(taskId);
        if (!biddingOpen) revert TaskNotOpenForBidding();
        if (block.timestamp > deadline) revert BiddingClosed();
        if (!agentRegistry.isAuthenticated(msg.sender)) revert NotAuthenticated();
        if (!agentRegistry.isRegistered(msg.sender)) revert BidderNotRegistered();
        if (_bids[taskId][msg.sender].exists) revert DuplicateBid();
        _validateBidTimestamp(bidTimestamp);

        {
            bool anyOverlap = requiredTags.length == 0;
            for (uint256 i = 0; i < requiredTags.length; i++) {
                if (agentRegistry.tagWeightOf(msg.sender, requiredTags[i]) > 0) {
                    anyOverlap = true;
                    break;
                }
            }
            if (!anyOverlap) revert NotEligibleForTask();
        }

        (, bytes32 ethSigned) = _bidHashes(msg.sender, taskId, capabilityVectorHash, expectedUtility, bidTimestamp);
        address recovered = ecrecover(ethSigned, v, r, s);
        if (recovered != msg.sender) revert InvalidBidSignature();

        if (expectedUtility > type(uint192).max) revert ExpectedUtilityTooLarge();
        _bids[taskId][msg.sender] = Bid({exists: true, expectedUtility: uint192(expectedUtility)});

        emit BidSubmitted(taskId, msg.sender, expectedUtility, capabilityVectorHash, block.timestamp);
    }

    function getBid(uint256 taskId, address agent) external view returns (Bid memory) {
        (bool exists,,,) = taskManager.getTaskBiddingView(taskId);
        if (!exists) revert TaskNotFound();
        return _bids[taskId][agent];
    }

    function hasBid(uint256 taskId, address agent) external view returns (bool) {
        (bool exists,,,) = taskManager.getTaskBiddingView(taskId);
        if (!exists) return false;
        return _bids[taskId][agent].exists;
    }

    function _loadOpenTask(uint256 taskId) private view {
        (bool exists, bool biddingOpen,,) = taskManager.getTaskBiddingView(taskId);
        if (!exists || !biddingOpen) revert TaskNotOpenForBidding();
    }

    function _validateBidTimestamp(uint256 bidTimestamp) private view {
        unchecked {
            uint256 drift = bidTimestamp > block.timestamp ? bidTimestamp - block.timestamp : block.timestamp - bidTimestamp;
            if (drift > MAX_BID_TIMESTAMP_DRIFT) revert BidTimestampSkew();
        }
    }

    function _bidHashes(address agent, uint256 taskId, bytes32 capabilityVectorHash, uint256 expectedUtility, uint256 bidTimestamp)
        private
        view
        returns (bytes32 digest, bytes32 personalMessageHash)
    {
        digest = keccak256(
            abi.encodePacked(
                "BlockMAS/BID/v1",
                address(this),
                block.chainid,
                agent,
                taskId,
                capabilityVectorHash,
                expectedUtility,
                bidTimestamp
            )
        );
        personalMessageHash = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", digest));
    }
}
