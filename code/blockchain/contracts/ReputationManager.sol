// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./interfaces/IAgentRegistry.sol";
import "./interfaces/ITaskManager.sol";

contract ReputationManager {
    uint256 public constant WAD = 1e18;

    IAgentRegistry public immutable agentRegistry;
    ITaskManager public immutable taskManager;
    uint256 public immutable LAMBDA_WAD;
    uint256 public immutable MU_WAD;

    mapping(uint256 taskId => bool) private _reputationRecorded;

    event ReputationUpdated(
        address indexed agent,
        uint256 oldReputation,
        uint256 newReputation,
        uint256 score,
        uint256 timestamp
    );

    error ZeroAgent();
    error AgentNotRegistered();
    error TaskNotFound();
    error NotSubmitter();
    error NotAssignee();
    error TaskNotTerminal();
    error ReputationAlreadyRecorded();
    error SitOutOfRange();
    error PerTagLengthMismatch();
    error InvalidSmoothingParams();

    constructor(address agentRegistry_, address taskManager_, uint256 lambdaWad_, uint256 muWad_) {
        if (lambdaWad_ >= WAD || muWad_ >= WAD) revert InvalidSmoothingParams();
        agentRegistry = IAgentRegistry(agentRegistry_);
        taskManager = ITaskManager(taskManager_);
        LAMBDA_WAD = lambdaWad_;
        MU_WAD = muWad_;
    }

    function updateReputation(address agent, uint256 taskId, uint256 SitWad, uint256[] calldata perTagObservationWad)
        external
    {
        if (agent == address(0)) revert ZeroAgent();
        if (SitWad > WAD) revert SitOutOfRange();
        if (!agentRegistry.isRegistered(agent)) revert AgentNotRegistered();

        (address submitter,,,, ITaskManager.TaskStatus status,) = taskManager.getTaskSummary(taskId);
        if (submitter == address(0)) revert TaskNotFound();
        (address assignee,) = taskManager.getAssignment(taskId);
        if (assignee == address(0)) revert TaskNotFound();
        if (assignee != agent) revert NotAssignee();
        if (msg.sender != submitter) revert NotSubmitter();
        if (status != ITaskManager.TaskStatus.Completed && status != ITaskManager.TaskStatus.Failed) {
            revert TaskNotTerminal();
        }
        if (_reputationRecorded[taskId]) revert ReputationAlreadyRecorded();

        _reputationRecorded[taskId] = true;

        uint256 oldRep = agentRegistry.reputationOf(agent);
        if (oldRep > WAD) oldRep = WAD;

        uint256 newRep = (LAMBDA_WAD * oldRep + (WAD - LAMBDA_WAD) * SitWad) / WAD;
        if (newRep > WAD) newRep = WAD;

        agentRegistry.setAgentReputation(agent, newRep);
        emit ReputationUpdated(agent, oldRep, newRep, SitWad, block.timestamp);

        bytes32[] memory tags = taskManager.getTaskRequiredTags(taskId);
        uint256 n = tags.length;
        if (n > 0) {
            bool useUniform = perTagObservationWad.length == 0;
            if (!useUniform && perTagObservationWad.length != n) {
                revert PerTagLengthMismatch();
            }
            for (uint256 i = 0; i < n; i++) {
                uint256 obs = useUniform ? SitWad : perTagObservationWad[i];
                if (obs > WAD) revert SitOutOfRange();
                agentRegistry.updateCapability(agent, tags[i], obs, MU_WAD);
            }
        }

        taskManager.markSettled(taskId);
    }
}
