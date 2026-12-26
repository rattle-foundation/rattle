#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Compares what each build of the program writes to standard error with what rustc's writes.
for program; do
  "$program" 2>&1 > /dev/null | diff "$(dirname "$0")/expected.txt" - || exit
done
