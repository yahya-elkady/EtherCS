#!/bin/sh
# Fetches the two libraries at fixed commits. Run from anywhere; they are not committed.
set -e
cd "$(dirname "$0")"

get() {  # url folder tag commit
    [ -d "lib/$2" ] || git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$3" "$1" "lib/$2"
    found=$(git -C "lib/$2" rev-parse HEAD)
    [ "$found" = "$4" ] || { echo "lib/$2 is at $found, expected $4" >&2; exit 1; }
}

get https://github.com/OpenZeppelin/openzeppelin-contracts.git openzeppelin-contracts v5.7.0 cab19933c33c2ad1d4c7a84864a3601dddfd16f3
get https://github.com/foundry-rs/forge-std.git forge-std v1.9.7 77041d2ce690e692d6e03cc812b57d1ddaa4d505
echo "libraries ready"
