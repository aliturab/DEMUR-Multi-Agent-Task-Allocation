// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface IAgentRegistry {
    function isRegistered(address agent) external view returns (bool);

    function isAuthenticated(address agent) external view returns (bool);

    function verifyCapabilities(address agent, bytes32[] calldata requiredTags)
        external
        view
        returns (bool eligible);

    function reputationOf(address agent) external view returns (uint256);

    function getAgentWorkload(address agent) external view returns (uint256);

    function bumpWorkload(address agent) external;

    function decrementWorkload(address agent) external;

    function setAgentReputation(address agent, uint256 newReputationWad) external;

    function tagWeightOf(address agent, bytes32 tag) external view returns (uint256);

    function applyCapabilityEMA(address agent, bytes32 tag, uint256 observationWad, uint256 muWad) external;

    function updateCapability(address agent, bytes32 tag, uint256 observationWad, uint256 muWad) external;

    function getReputationManager() external view returns (address);
}
