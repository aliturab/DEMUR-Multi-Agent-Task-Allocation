// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./interfaces/IAgentRegistry.sol";
import "./interfaces/ITaskManager.sol";

contract MessageAnchor {
    IAgentRegistry public immutable agentRegistry;
    ITaskManager public immutable taskManager;

    event ActionLogged(
        uint256 indexed taskId,
        address indexed agent,
        bytes32 indexed actionType,
        bytes32 payloadHash,
        uint256 timestamp
    );

    error AgentNotRegistered();
    error TaskNotFound();
    error ActionTimestampSkew();
    error NotAuthenticated();

    uint256 public constant MAX_ACTION_TIMESTAMP_DRIFT = 15 minutes;

    constructor(address agentRegistry_, address taskManager_) {
        agentRegistry = IAgentRegistry(agentRegistry_);
        taskManager = ITaskManager(taskManager_);
    }

    function logAction(uint256 taskId, bytes32 actionType, bytes32 payloadHash, uint256 actionTimestamp) external {
        if (!agentRegistry.isRegistered(msg.sender)) revert AgentNotRegistered();
        if (!agentRegistry.isAuthenticated(msg.sender)) revert NotAuthenticated();

        (bool exists,,,) = taskManager.getTaskBiddingView(taskId);
        if (!exists) revert TaskNotFound();

        _validateActionTimestamp(actionTimestamp);

        emit ActionLogged(taskId, msg.sender, actionType, payloadHash, actionTimestamp);

        taskManager.notifyActionLogged(msg.sender, taskId, actionType);
    }

    function _validateActionTimestamp(uint256 actionTimestamp) private view {
        unchecked {
            uint256 drift = actionTimestamp > block.timestamp
                ? actionTimestamp - block.timestamp
                : block.timestamp - actionTimestamp;
            if (drift > MAX_ACTION_TIMESTAMP_DRIFT) revert ActionTimestampSkew();
        }
    }
}
