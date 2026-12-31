// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `lsp`: a language server for Rattle source files (`.rt` and `.rs`). An editor starts the `lsp` program and speaks the Language Server
//! Protocol with it over standard input and output.
//!
//! Owns two separate things. Errors come from a check command that the user
//! gives, such as a `rattle mir` step: `check` runs it in `shadow`, a copy of
//! the workspace in which each unsaved file has the editor's text, and `report`
//! reads what it printed. Hover, go to definition and completion come from
//! `source` and `lookup`, which read the text alone. They go by names and
//! scopes and never by types, so they can offer more than one answer. `uses`
//! finds references and renames, and refuses a rename that it is not sure of;
//! `symbols` lists what a file declares.
//!
//! Open proof goals come from a second command, `goals`, which runs when a
//! file is saved and prints the lines of `stack/cargo-rattle/PROVE-JSON.md`:
//! they become diagnostics, hover and an action that adds the answer to `proofs/`.
//!
//! No text in a workspace chooses what is run: the check command and the goals
//! command come from the editor's own settings only.

mod args;
mod check;
mod frame;
mod goals;
mod lexer;
mod lookup;
mod place;
mod report;
mod server;
mod shadow;
mod source;
mod symbols;
mod uses;
mod workspace;

pub use args::commands;
pub use server::{run, Server};

/// Writes `text` to `out`. A reader that has gone, such as `head` when it has its lines, has what it
/// wanted: that is no error.
pub fn print(text: &str, out: &mut impl std::io::Write) -> Result<(), String> {
    match out.write_all(text.as_bytes()).and_then(|()| out.flush()) {
        Err(error) if error.kind() != std::io::ErrorKind::BrokenPipe => Err(format!("can't write to standard output: {error}")),
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests;
