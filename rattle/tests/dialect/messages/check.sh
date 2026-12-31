#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Runs each build of the program in each way that it panics.
for program; do
  for way in add borrow divide index key radix range remove sum unwrap wide_add wide_assign wide_divide wide_multiply \
    wide_negate wide_precision wide_remainder wide_shift wide_subtract wide_width wide_written within zero; do
    "$program" $way 2>&1 | cat
  done 2> /dev/null | diff "$(dirname "$0")/messages.txt" - || exit
done
