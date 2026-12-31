// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The arguments of a command line: flags, options with values, positional arguments and subcommands, with `--help`,
//! `--version` and errors that say what to write. The name is Rust's word for them (`std::env::args`).
//!
//! Describe the command with [`Command`] and [`Arg`], and read the line with [`Command::parse_env`], or with
//! [`Command::parse`], which does no I/O.
//!
//! Owns: `Command`, `Arg`, `Matches`, `Stop`. Pure parts: everything but `run`, which reads the process's arguments,
//! prints and exits. Never absorbs: configuration files, environment variables, shell completion.

mod help;
mod matches;
mod parse;
mod run;
// `scan.rt` beside it is the same text with contracts, and Rattle refuses a module that has two files.
#[path = "scan.rs"]
mod scan;
mod spec;

pub use matches::Matches;
pub use spec::{Arg, Command};

/// Why a command line gave no [`Matches`]: the text to print. `Error` goes to standard error with exit status 2.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Stop {
    Help(String),
    Version(String),
    Error(String),
}

impl std::fmt::Display for Stop {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Stop::Help(text) | Stop::Version(text) | Stop::Error(text) => f.write_str(text.trim_end()),
        }
    }
}

impl std::error::Error for Stop {}

#[cfg(test)]
mod tests;
