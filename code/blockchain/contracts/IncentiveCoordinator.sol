// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./BidManager.sol";
import "./interfaces/IIncentiveCoordinator.sol";
import "./interfaces/ITaskManager.sol";












contract IncentiveCoordinator is IIncentiveCoordinator {
    uint256 public constant WAD = 1e18;




    uint256 internal constant W_ASSIGN = 1e18;


    uint256 internal constant W_UTIL = 0;


    uint256 public constant MAX_CANDIDATES = 64;

    ITaskManager public immutable taskManager;
    BidManager public immutable bidManager;

    error ZeroTaskManager();
    error ZeroBidManager();
    error EmptyCandidates();
    error TooManyCandidates();
    error NotSubmitter();
    error NoEligibleBidder();

    constructor(address taskManager_, address bidManager_) {
        if (taskManager_ == address(0)) revert ZeroTaskManager();
        if (bidManager_ == address(0)) revert ZeroBidManager();
        taskManager = ITaskManager(taskManager_);
        bidManager = BidManager(bidManager_);
    }





    function allocationScore(uint256 taskId, address agent) public view returns (uint256 scoreWad) {
        if (!bidManager.hasBid(taskId, agent)) {
            return 0;
        }
        BidManager.Bid memory b = bidManager.getBid(taskId, agent);
        if (!b.exists) {
            return 0;
        }

        uint256 assignPart = taskManager.expectedAssignmentScore(taskId, agent);
        uint256 u = b.expectedUtility;
        if (u > WAD) {
            u = WAD;
        }
        scoreWad = (assignPart * W_ASSIGN + u * W_UTIL) / WAD;
    }

    function _selectAssignee(uint256 taskId, address[] calldata candidates)
        internal
        view
        returns (address winner, uint256 winnerScoreWad)
    {
        if (candidates.length == 0) revert EmptyCandidates();
        if (candidates.length > MAX_CANDIDATES) revert TooManyCandidates();

        uint256 bestScore;
        address bestAgent = address(0);
        bool found;

        for (uint256 i = 0; i < candidates.length; i++) {
            address a = candidates[i];
            if (a == address(0)) {
                continue;
            }
            uint256 s = allocationScore(taskId, a);
            if (s == 0) {
                continue;
            }
            if (!found || s > bestScore || (s == bestScore && uint160(a) < uint160(bestAgent))) {
                bestScore = s;
                bestAgent = a;
                found = true;
            }
        }

        if (!found || bestAgent == address(0)) {
            revert NoEligibleBidder();
        }
        return (bestAgent, bestScore);
    }


    function selectAssignee(uint256 taskId, address[] calldata candidates)
        external
        view
        returns (address winner, uint256 winnerScoreWad)
    {
        return _selectAssignee(taskId, candidates);
    }


    function coordinatorAssign(uint256 taskId, address[] calldata candidates) external {
        (address submitter,,,,,) = taskManager.getTaskSummary(taskId);
        if (msg.sender != submitter) revert NotSubmitter();

        (address winner,) = _selectAssignee(taskId, candidates);
        uint256 expected = taskManager.expectedAssignmentScore(taskId, winner);
        taskManager.assignTask(taskId, winner, expected);
    }
}
