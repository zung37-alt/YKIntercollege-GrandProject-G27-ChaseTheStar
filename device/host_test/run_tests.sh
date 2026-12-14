#!/usr/bin/env bash
# Host tests for the ESP32 firmware (no hardware needed). Needs g++.
set -e; cd "$(dirname "$0")"
g++ -O1 -std=c++17 -I. -x c++ harness.cpp -o /tmp/g27_harness && /tmp/g27_harness replay.tsv | tail -1
g++ -O1 -std=c++17 -I. -x c++ busy_test.cpp -o /tmp/g27_busy && /tmp/g27_busy
