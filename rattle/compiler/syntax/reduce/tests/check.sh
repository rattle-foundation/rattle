#!/usr/bin/env bash
# Stands for a fault of the compiler: it is there as long as the file calls `fault`.
grep -q 'fault(total)' "$1"
