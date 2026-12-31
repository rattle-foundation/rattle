// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The only I/O: the process's arguments in, and for a `Stop` the text out and the exit.

use std::io::Write;

use crate::{Command, Matches, Stop};

impl Stop {
    /// Prints it and ends the process: help and the version to standard output with status 0, an error to standard
    /// error with status 2.
    pub fn exit(self) -> ! {
        // A reader that went away (`app --help | head`) is no reason to panic, so what `write` says is not asked.
        match self {
            Stop::Help(text) | Stop::Version(text) => {
                let _ = writeln!(std::io::stdout(), "{text}");
                std::process::exit(0)
            }
            Stop::Error(text) => {
                let _ = writeln!(std::io::stderr(), "{text}");
                std::process::exit(2)
            }
        }
    }
}

impl Command {
    /// Reads the process's own arguments; on `--help`, `--version` or a mistake it prints and ends the process.
    pub fn parse_env(&self) -> Matches {
        match self.parse(std::env::args_os().skip(1)) {
            Ok(matches) => matches,
            Err(stop) => stop.exit(),
        }
    }
}
