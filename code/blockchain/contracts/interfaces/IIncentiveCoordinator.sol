// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface IIncentiveCoordinator {
    function allocationScore(uint256 taskId, address agent) external view returns (uint256 scoreWad);

    function selectAssignee(uint256 taskId, address[] calldata candidates)
        external
        view
        returns (address winner, uint256 winnerScoreWad);

    function coordinatorAssign(uint256 taskId, address[] calldata candidates) external;
}
