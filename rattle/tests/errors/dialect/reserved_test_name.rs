// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// The test harness runs whatever a crate exports under a name that starts with `__test_`, so an
// import can't give such a name.

pub fn not_a_test() {}

pub use not_a_test as __test_13050125535549838608;

pub use not_a_test as test_name;
