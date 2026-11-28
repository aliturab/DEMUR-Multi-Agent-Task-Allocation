// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface ITaskManager {
    enum TaskStatus {
        None,
        BiddingOpen,
        Assigned,
        InProgress,
        Completed,
        Failed,
        Settled
    }

    function getTaskBiddingView(uint256 taskId)
        external
        view
        returns (bool exists, bool biddingOpen, uint256 deadline, bytes32[] memory requiredTags);

    function getTaskSummary(uint256 taskId)
        external
        view
        returns (
            address submitter,
            bytes32 metadataHash,
            uint256 reward,
            uint256 deadline,
            TaskStatus status,
            uint256 createdAt
        );

    function getAssignment(uint256 taskId) external view returns (address assignee, uint256 assignmentScore);

    function getTaskRequiredTags(uint256 taskId) external view returns (bytes32[] memory);

    function expectedAssignmentScore(uint256 taskId, address assignee) external view returns (uint256 scoreWad);

    function assignTask(uint256 taskId, address assignee, uint256 scoreWad) external;

    function notifyActionLogged(address agent, uint256 taskId, bytes32 actionType) external;

    function markSettled(uint256 taskId) external;

    function initializeCallbacks(address bidManager_, address messageAnchor_) external;

    function setIncentiveCoordinator(address coordinator) external;

    function incentiveCoordinator() external view returns (address);

    function latestTaskId() external view returns (uint256);

    function emitTaskBatch(
        bytes[] calldata metadatas,
        bytes32[][] calldata requiredTagsList,
        bytes[] calldata constraintsList,
        bytes32[] calldata metadataHashes,
        uint256[] calldata rewards,
        uint256[] calldata deadlines
    ) external returns (uint256[] memory taskIds);
}
