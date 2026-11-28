// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

interface IBidManager {
    function hasBid(uint256 taskId, address agent) external view returns (bool);
}
