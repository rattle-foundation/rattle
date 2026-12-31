// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `db FILE SQL`: runs one statement on the database file FILE and prints
//! what it returns, one row a line, values split by tabs (see `db::run`).

fn main() {
    let words: Vec<String> = std::env::args().skip(1).collect();
    let status = db::run::run(&words, &mut std::io::stdout().lock(), &mut std::io::stderr().lock());
    std::process::exit(status);
}
