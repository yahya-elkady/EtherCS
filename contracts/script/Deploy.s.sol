// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";

import {EtherCSEscrow} from "../src/EtherCSEscrow.sol";
import {IUSDC} from "../src/IUSDC.sol";

/// Deploys to the Amoy testnet only. A mainnet deployment waits for an audit and the legal work.
contract Deploy is Script {
    function run() external {
        require(block.chainid == 80002, "Amoy only");
        vm.startBroadcast();
        EtherCSEscrow escrow = new EtherCSEscrow(
            IUSDC(vm.envAddress("USDC_ADDRESS")),
            vm.envAddress("GUARDIAN"),
            vm.envAddress("VERIFIER"),
            vm.envAddress("FEE_RECIPIENT"),
            150
        );
        vm.stopBroadcast();
        console.log("EtherCSEscrow:", address(escrow));
    }
}
