// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

import "./interfaces/IAgentRegistry.sol";

contract AgentRegistry is IAgentRegistry {
    uint256 public constant WAD = 1e18;

    struct Agent {
        uint96 reputation;
        uint96 workload;
        uint56 authNonce;
        bool registered;
    }

    uint256 public constant MAX_CAPABILITY_TAGS = 32;

    mapping(address agent => Agent) private _agents;
    mapping(bytes32 agentId => bool) private _agentIdTaken;
    mapping(bytes32 pubkeyHash => bool) private _pubkeyTaken;
    mapping(address agent => mapping(bytes32 tag => uint256 weightWad)) private _capWeight;
    mapping(address agent => mapping(bytes32 tag => bool)) private _declaredTag;

    uint256 private _registrationCount;

    event AgentRegistered(
        address indexed agent,
        bytes32 indexed agentId,
        bytes32 indexed role,
        bytes32[] capabilityTags,
        bytes pubkey,
        uint256 initialReputation,
        uint256 workload,
        uint256 timestamp
    );

    event AgentAuthenticated(address indexed agent, bytes32 indexed challengeHash, uint256 timestamp);

    event CapabilityUpdated(
        address indexed agent, bytes32 indexed tag, uint256 oldWeight, uint256 newWeight, uint256 timestamp
    );

    error PubKeyInvalidLength();
    error PubKeyAlreadyRegistered();
    error AgentIdAlreadyTaken();
    error AgentIdZero();
    error AgentAlreadyRegistered();
    error AgentNotRegistered();
    error CapabilityTagNotDeclared();
    error CapabilityTagLimitExceeded();
    error AuthExpired();
    error AuthInvalidSignature();
    error LinkagesAlreadyInitialized();
    error ZeroAddress();
    error OnlyTaskManager();
    error OnlyReputationManager();
    error InitialReputationTooHigh();
    error InvalidMu();
    error ObservationTooHigh();

    address private _taskManager;
    address private _reputationManager;

    function registrationCount() external view returns (uint256) {
        return _registrationCount;
    }

    function isRegistered(address a) external view returns (bool) {
        return _agents[a].registered;
    }

    function isAuthenticated(address agent) external view returns (bool) {
        return _agents[agent].authNonce >= 1;
    }

    function getReputationManager() external view returns (address) {
        return _reputationManager;
    }

    function registerAgent(
        bytes32 agentId,
        bytes32 role,
        bytes32[] calldata capabilityTags,
        bytes calldata pubkey,
        uint256 initialReputationWad
    ) external {
        if (agentId == bytes32(0)) revert AgentIdZero();
        if (_agents[msg.sender].registered) revert AgentAlreadyRegistered();
        if (_agentIdTaken[agentId]) revert AgentIdAlreadyTaken();
        if (initialReputationWad > WAD) revert InitialReputationTooHigh();

        _validatePubkey(pubkey);
        bytes32 pkHash = keccak256(pubkey);
        if (_pubkeyTaken[pkHash]) revert PubKeyAlreadyRegistered();
        if (capabilityTags.length > MAX_CAPABILITY_TAGS) revert CapabilityTagLimitExceeded();

        _agentIdTaken[agentId] = true;
        _pubkeyTaken[pkHash] = true;
        _registrationCount++;

        uint96 l0 = uint96(uint256(keccak256(abi.encodePacked(msg.sender, "l0"))) % 3);
        _agents[msg.sender] =
            Agent({reputation: uint96(initialReputationWad), workload: l0, authNonce: 0, registered: true});

        uint256 n = capabilityTags.length;
        for (uint256 i = 0; i < n; i++) {
            bytes32 t = capabilityTags[i];
            _declaredTag[msg.sender][t] = true;
            uint256 w0 = _initialCapWeight(msg.sender, t);
            _capWeight[msg.sender][t] = w0;
            emit CapabilityUpdated(msg.sender, t, 0, w0, block.timestamp);
        }

        emit AgentRegistered(
            msg.sender, agentId, role, capabilityTags, pubkey, initialReputationWad, l0, block.timestamp
        );
    }

    function getAgent(address agentAddr) external view returns (Agent memory) {
        Agent memory ag = _agents[agentAddr];
        if (!ag.registered) revert AgentNotRegistered();
        return ag;
    }

    function getAuthenticateHashes(address agent, uint256 deadline)
        external
        view
        returns (bytes32 digest, bytes32 personalMessageHash)
    {
        (digest, personalMessageHash) = _authenticateHashes(agent, deadline);
    }

    function authenticate(uint256 deadline, uint8 v, bytes32 r, bytes32 s) external {
        if (block.timestamp > deadline) revert AuthExpired();
        Agent storage a = _agents[msg.sender];
        if (!a.registered) revert AgentNotRegistered();

        (bytes32 digest, bytes32 ethSigned) = _authenticateHashes(msg.sender, deadline);
        address recovered = ecrecover(ethSigned, v, r, s);
        if (recovered != msg.sender) revert AuthInvalidSignature();

        unchecked {
            a.authNonce++;
        }
        emit AgentAuthenticated(msg.sender, digest, block.timestamp);
    }

    function verifyCapabilities(address agentAddr, bytes32[] calldata requiredTags)
        external
        view
        returns (bool eligible)
    {
        if (!_agents[agentAddr].registered) return false;

        uint256 reqLen = requiredTags.length;
        for (uint256 i = 0; i < reqLen; i++) {
            if (!_declaredTag[agentAddr][requiredTags[i]]) return false;
        }
        return true;
    }

    function initializeLinkages(address taskManager_, address reputationManager_) external {
        if (_taskManager != address(0) || _reputationManager != address(0)) revert LinkagesAlreadyInitialized();
        if (taskManager_ == address(0) || reputationManager_ == address(0)) revert ZeroAddress();
        _taskManager = taskManager_;
        _reputationManager = reputationManager_;
    }

    function reputationOf(address agentAddr) external view returns (uint256) {
        return _agents[agentAddr].reputation;
    }

    function getAgentWorkload(address agentAddr) external view returns (uint256) {
        return _agents[agentAddr].workload;
    }

    function tagWeightOf(address agent, bytes32 tag) external view returns (uint256) {
        return _capWeight[agent][tag];
    }

    function bumpWorkload(address agent) external {
        if (msg.sender != _taskManager) revert OnlyTaskManager();
        Agent storage a = _agents[agent];
        if (!a.registered) revert AgentNotRegistered();
        unchecked {
            a.workload += 1;
        }
    }

    function decrementWorkload(address agent) external {
        if (msg.sender != _taskManager) revert OnlyTaskManager();
        Agent storage a = _agents[agent];
        if (!a.registered) revert AgentNotRegistered();
        if (a.workload > 0) {
            unchecked {
                a.workload -= 1;
            }
        }
    }

    function setAgentReputation(address agent, uint256 newReputationWad) external {
        if (msg.sender != _reputationManager) revert OnlyReputationManager();
        Agent storage a = _agents[agent];
        if (!a.registered) revert AgentNotRegistered();
        uint256 clamped = newReputationWad > WAD ? WAD : newReputationWad;
        a.reputation = uint96(clamped);
    }

    function applyCapabilityEMA(address agent, bytes32 tag, uint256 observationWad, uint256 muWad) external {
        if (msg.sender != _reputationManager) revert OnlyReputationManager();
        _applyCapabilityEMA(agent, tag, observationWad, muWad);
    }

    function updateCapability(address agent, bytes32 tag, uint256 observationWad, uint256 muWad) external {
        if (msg.sender != _reputationManager) revert OnlyReputationManager();
        _applyCapabilityEMA(agent, tag, observationWad, muWad);
    }

    function _applyCapabilityEMA(address agent, bytes32 tag, uint256 observationWad, uint256 muWad) private {
        if (muWad >= WAD) revert InvalidMu();
        if (observationWad > WAD) revert ObservationTooHigh();
        if (!_agents[agent].registered) revert AgentNotRegistered();
        uint256 oldW = _capWeight[agent][tag];

        uint256 newW = (muWad * oldW + (WAD - muWad) * observationWad) / WAD;
        if (newW > WAD) newW = WAD;

        _capWeight[agent][tag] = newW;
        emit CapabilityUpdated(agent, tag, oldW, newW, block.timestamp);
    }

    function _initialCapWeight(address agent, bytes32 tag) private pure returns (uint256) {
        uint256 h = uint256(keccak256(abi.encodePacked(agent, tag)));
        return 5e17 + (h % 35e16);
    }

    function _validatePubkey(bytes calldata pubkey) private pure {
        uint256 len = pubkey.length;
        if (len != 64 && len != 65) revert PubKeyInvalidLength();
    }

    function _authenticateHashes(address agent, uint256 deadline)
        private
        view
        returns (bytes32 digest, bytes32 personalMessageHash)
    {
        Agent storage a = _agents[agent];
        if (!a.registered) revert AgentNotRegistered();
        digest = keccak256(
            abi.encodePacked(
                "BlockMAS/AUTH/v1", address(this), block.chainid, agent, uint256(a.authNonce), deadline
            )
        );
        personalMessageHash = keccak256(abi.encodePacked("\x19Ethereum Signed Message:\n32", digest));
    }
}
