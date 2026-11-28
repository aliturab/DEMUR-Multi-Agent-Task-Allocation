// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./interfaces/IAgentRegistry.sol";
import "./interfaces/IBidManager.sol";
import "./interfaces/ITaskManager.sol";

contract TaskManager is ITaskManager {
    uint256 public constant WAD = 1e18;

    bytes32 public constant ACTION_ACCEPT = keccak256("ACCEPT");
    bytes32 public constant ACTION_RESULT_OK = keccak256("RESULT_OK");
    bytes32 public constant ACTION_RESULT_FAIL = keccak256("RESULT_FAIL");

    uint256 internal constant W_REP = 3e17;
    uint256 internal constant W_CAP = 5e17;
    uint256 internal constant W_LOAD = 2e17;
    uint256 internal constant WORKLOAD_NORM = 5;

    IAgentRegistry public immutable agentRegistry;

    uint256 private _latestTaskId;

    struct Task {
        address submitter;
        ITaskManager.TaskStatus status;
        uint64 deadline;
        address assignee;
        uint64 createdAt;
        uint256 assignmentScoreWad;
        bytes32[] requiredTags;
        bytes32 metadataHash;
        uint256 reward;
    }

    mapping(uint256 taskId => Task) private _tasks;

    address private _messageAnchor;
    address private _bidManager;
    address private _incentiveCoordinator;
    bool private _callbacksInitialized;

    event TaskSubmitted(
        uint256 indexed taskId,
        address indexed submitter,
        bytes32[] requiredTags,
        uint256 reward,
        uint256 deadline,
        bytes32 metadataHash,
        bytes metadata,
        bytes constraints,
        uint256 timestamp
    );

    event TaskAssigned(
        uint256 indexed taskId,
        address indexed agent,
        uint256 score,
        uint256 workloadAtAssignment,
        uint256 timestamp
    );

    event TaskCompleted(
        uint256 indexed taskId, address indexed assignee, bool success, uint256 timestamp
    );

    error SubmitterNotRegistered();
    error NotAuthenticated();
    error DeadlineNotInFuture();
    error RequiredTagsLimitExceeded();
    error MetadataTooLarge();
    error ConstraintsTooLarge();
    error TaskNotFound();
    error NotSubmitter();
    error TaskNotOpenForAssignment();
    error AssigneeNotRegistered();
    error ZeroAssignee();
    error CallbacksAlreadyInitialized();
    error CallbacksNotInitialized();
    error ZeroCallbackAddress();
    error NotMessageAnchor();
    error NotReputationManager();
    error NoBidForAssignee();
    error AssignmentScoreMismatch();
    error InvalidActionForState();
    error NotAssignee();
    error IncentiveCoordinatorAlreadySet();

    uint256 public constant MAX_REQUIRED_TAGS = 32;
    uint256 public constant MAX_METADATA_BYTES = 16_384;
    uint256 public constant MAX_CONSTRAINTS_BYTES = 8_192;
    uint256 public constant MAX_TASK_BATCH = 5;

    error TaskBatchLengthMismatch();
    error TaskBatchEmpty();
    error TaskBatchTooLarge();

    constructor(address agentRegistry_) {
        agentRegistry = IAgentRegistry(agentRegistry_);
    }

    function initializeCallbacks(address bidManager_, address messageAnchor_) external {
        if (_callbacksInitialized) revert CallbacksAlreadyInitialized();
        if (bidManager_ == address(0) || messageAnchor_ == address(0)) revert ZeroCallbackAddress();
        _bidManager = bidManager_;
        _messageAnchor = messageAnchor_;
        _callbacksInitialized = true;
    }

    function setIncentiveCoordinator(address coordinator) external {
        if (!_callbacksInitialized) revert CallbacksNotInitialized();
        if (_incentiveCoordinator != address(0)) revert IncentiveCoordinatorAlreadySet();
        if (coordinator == address(0)) revert ZeroCallbackAddress();
        _incentiveCoordinator = coordinator;
    }

    function incentiveCoordinator() external view returns (address) {
        return _incentiveCoordinator;
    }

    function latestTaskId() external view returns (uint256) {
        return _latestTaskId;
    }

    modifier onlyMessageAnchor() {
        if (!_callbacksInitialized) revert CallbacksNotInitialized();
        if (msg.sender != _messageAnchor) revert NotMessageAnchor();
        _;
    }

    function submitTask(
        bytes calldata metadata,
        bytes32[] calldata requiredTags,
        bytes calldata constraints,
        bytes32 metadataHash,
        uint256 reward,
        uint256 deadline
    ) external returns (uint256 taskId) {
        return _submitTaskFor(msg.sender, metadata, requiredTags, constraints, metadataHash, reward, deadline);
    }

    function emitTaskBatch(
        bytes[] calldata metadatas,
        bytes32[][] calldata requiredTagsList,
        bytes[] calldata constraintsList,
        bytes32[] calldata metadataHashes,
        uint256[] calldata rewards,
        uint256[] calldata deadlines
    ) external returns (uint256[] memory taskIds) {
        uint256 n = metadatas.length;
        if (n == 0) revert TaskBatchEmpty();
        if (n > MAX_TASK_BATCH) revert TaskBatchTooLarge();
        if (
            requiredTagsList.length != n || constraintsList.length != n || metadataHashes.length != n
                || rewards.length != n || deadlines.length != n
        ) {
            revert TaskBatchLengthMismatch();
        }
        if (!agentRegistry.isAuthenticated(msg.sender)) revert NotAuthenticated();
        if (!agentRegistry.isRegistered(msg.sender)) revert SubmitterNotRegistered();

        taskIds = new uint256[](n);
        for (uint256 i = 0; i < n; i++) {
            taskIds[i] = _submitTaskFor(
                msg.sender,
                metadatas[i],
                requiredTagsList[i],
                constraintsList[i],
                metadataHashes[i],
                rewards[i],
                deadlines[i]
            );
        }
    }

    function _submitTaskFor(
        address submitter,
        bytes calldata metadata,
        bytes32[] calldata requiredTags,
        bytes calldata constraints,
        bytes32 metadataHash,
        uint256 reward,
        uint256 deadline
    ) private returns (uint256 taskId) {
        if (!agentRegistry.isAuthenticated(submitter)) revert NotAuthenticated();
        if (!agentRegistry.isRegistered(submitter)) revert SubmitterNotRegistered();
        if (deadline <= block.timestamp) revert DeadlineNotInFuture();
        if (requiredTags.length > MAX_REQUIRED_TAGS) revert RequiredTagsLimitExceeded();
        if (metadata.length > MAX_METADATA_BYTES) revert MetadataTooLarge();
        if (constraints.length > MAX_CONSTRAINTS_BYTES) revert ConstraintsTooLarge();

        taskId = ++_latestTaskId;
        Task storage t = _tasks[taskId];
        t.submitter = submitter;
        t.status = ITaskManager.TaskStatus.BiddingOpen;
        t.deadline = deadline > type(uint64).max ? type(uint64).max : uint64(deadline);
        t.createdAt = uint64(block.timestamp);
        t.metadataHash = metadataHash;
        t.reward = reward;

        uint256 n = requiredTags.length;
        for (uint256 i = 0; i < n; i++) {
            t.requiredTags.push(requiredTags[i]);
        }

        emit TaskSubmitted(
            taskId, submitter, requiredTags, reward, deadline, metadataHash, metadata, constraints, block.timestamp
        );
    }

    function getTaskRequiredTags(uint256 taskId) external view returns (bytes32[] memory) {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();
        uint256 n = t.requiredTags.length;
        bytes32[] memory out = new bytes32[](n);
        for (uint256 i = 0; i < n; i++) {
            out[i] = t.requiredTags[i];
        }
        return out;
    }

    function expectedAssignmentScore(uint256 taskId, address assignee) public view returns (uint256 scoreWad) {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) return 0;
        if (!agentRegistry.isRegistered(assignee)) return 0;

        uint256 rep = agentRegistry.reputationOf(assignee);
        if (rep > WAD) rep = WAD;

        uint256 n = t.requiredTags.length;
        uint256 capMeanWad = WAD;
        if (n > 0) {
            uint256 sum;
            for (uint256 i = 0; i < n; i++) {
                uint256 w = agentRegistry.tagWeightOf(assignee, t.requiredTags[i]);
                if (w > WAD) w = WAD;
                sum += w;
            }
            capMeanWad = sum / n;
        }

        uint256 wl = agentRegistry.getAgentWorkload(assignee);
        uint256 wlNorm = wl >= WORKLOAD_NORM ? WAD : (wl * WAD) / WORKLOAD_NORM;
        uint256 base = (rep * W_REP + capMeanWad * W_CAP) / WAD;
        uint256 loadPart = (wlNorm * W_LOAD) / WAD;
        scoreWad = base > loadPart ? base - loadPart : 0;
    }

    function assignTask(uint256 taskId, address assignee, uint256 scoreWad) external {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();
        if (msg.sender != t.submitter && msg.sender != _incentiveCoordinator) revert NotSubmitter();
        if (t.status != ITaskManager.TaskStatus.BiddingOpen) revert TaskNotOpenForAssignment();
        if (assignee == address(0)) revert ZeroAssignee();
        if (!agentRegistry.isRegistered(assignee)) revert AssigneeNotRegistered();
        if (!_callbacksInitialized) revert CallbacksNotInitialized();
        if (!IBidManager(_bidManager).hasBid(taskId, assignee)) revert NoBidForAssignee();

        uint256 expected = expectedAssignmentScore(taskId, assignee);
        if (scoreWad != expected) revert AssignmentScoreMismatch();

        t.assignee = assignee;
        t.assignmentScoreWad = scoreWad;
        t.status = ITaskManager.TaskStatus.Assigned;

        agentRegistry.bumpWorkload(assignee);
        uint256 workloadAtAssignment = agentRegistry.getAgentWorkload(assignee);

        emit TaskAssigned(taskId, assignee, scoreWad, workloadAtAssignment, block.timestamp);
    }

    function notifyActionLogged(address agent, uint256 taskId, bytes32 actionType) external onlyMessageAnchor {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();

        if (t.status == ITaskManager.TaskStatus.Assigned) {
            if (agent != t.assignee) revert NotAssignee();
            if (actionType != ACTION_ACCEPT) revert InvalidActionForState();
            t.status = ITaskManager.TaskStatus.InProgress;
            return;
        }

        if (t.status == ITaskManager.TaskStatus.InProgress) {
            if (agent != t.assignee) revert NotAssignee();
            if (actionType == ACTION_RESULT_OK) {
                t.status = ITaskManager.TaskStatus.Completed;
                emit TaskCompleted(taskId, t.assignee, true, block.timestamp);
                return;
            }
            if (actionType == ACTION_RESULT_FAIL) {
                t.status = ITaskManager.TaskStatus.Failed;
                emit TaskCompleted(taskId, t.assignee, false, block.timestamp);
                return;
            }
            return;
        }

        if (
            t.status == ITaskManager.TaskStatus.Completed || t.status == ITaskManager.TaskStatus.Failed
                || t.status == ITaskManager.TaskStatus.Settled
        ) {
            revert InvalidActionForState();
        }

        revert InvalidActionForState();
    }

    function markSettled(uint256 taskId) external {
        address rm = agentRegistry.getReputationManager();
        if (msg.sender != rm) revert NotReputationManager();

        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();
        if (t.status != ITaskManager.TaskStatus.Completed && t.status != ITaskManager.TaskStatus.Failed) {
            revert InvalidActionForState();
        }

        address assignee = t.assignee;
        t.status = ITaskManager.TaskStatus.Settled;

        if (assignee != address(0)) {
            agentRegistry.decrementWorkload(assignee);
        }
    }

    function getTaskBiddingView(uint256 taskId)
        external
        view
        returns (bool exists, bool biddingOpen, uint256 deadline, bytes32[] memory requiredTags)
    {
        Task storage t = _tasks[taskId];
        exists = t.submitter != address(0);
        if (!exists) {
            return (false, false, 0, new bytes32[](0));
        }
        biddingOpen = t.status == ITaskManager.TaskStatus.BiddingOpen;
        deadline = t.deadline;
        uint256 n = t.requiredTags.length;
        requiredTags = new bytes32[](n);
        for (uint256 i = 0; i < n; i++) {
            requiredTags[i] = t.requiredTags[i];
        }
    }

    function getAssignment(uint256 taskId) external view returns (address assignee, uint256 assignmentScore) {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();
        return (t.assignee, t.assignmentScoreWad);
    }

    function getTask(uint256 taskId) external view returns (Task memory) {
        Task memory tk = _tasks[taskId];
        if (tk.submitter == address(0)) revert TaskNotFound();
        return tk;
    }

    function getTaskSummary(uint256 taskId)
        external
        view
        returns (
            address submitter,
            bytes32 metadataHash,
            uint256 reward,
            uint256 deadline,
            ITaskManager.TaskStatus status,
            uint256 createdAt
        )
    {
        Task storage t = _tasks[taskId];
        if (t.submitter == address(0)) revert TaskNotFound();
        return (t.submitter, t.metadataHash, t.reward, t.deadline, t.status, t.createdAt);
    }
}
